use anyhow::{anyhow, bail, Context, Result};
use rmcp::{
    ClientLifecycleMode, ClientServiceExt,
    model::{CallToolRequestParams, ClientCapabilities, ClientConfig, Implementation, ProtocolVersion},
    transport::StreamableHttpClientTransport,
};
use serde_json::Value;
use std::{env, path::PathBuf, time::Duration};

fn required_env(name: &str) -> Result<String> {
    env::var(name).with_context(|| format!("required environment variable {name} is missing"))
}

async fn control(client: &reqwest::Client, base: &str, method: &str, path: &str) -> Result<Value> {
    let url = format!("{base}{path}");
    let request = match method {
        "GET" => client.get(url),
        "POST" => client.post(url),
        _ => bail!("unsupported control method"),
    };
    let response = request.send().await?.error_for_status()?;
    Ok(response.json::<Value>().await?)
}

fn tool_json(result: impl serde::Serialize) -> Result<Value> {
    let value = serde_json::to_value(result)?;
    let blocks = value["content"]
        .as_array()
        .ok_or_else(|| anyhow!("MCP result has no content array"))?;
    let text = blocks
        .iter()
        .find(|block| block["type"] == "text")
        .and_then(|block| block["text"].as_str())
        .ok_or_else(|| anyhow!("MCP result has no JSON text content"))?;
    let parsed: Value = serde_json::from_str(text)?;
    if !parsed.is_object() {
        bail!("MCP tool result text was not a JSON object");
    }
    Ok(parsed)
}

fn recipient_epoch_guard(result: Value, current_epoch: &Value) -> Result<Value, &'static str> {
    if &result["issued_epoch"] != current_epoch {
        return Err("stale authorization epoch");
    }
    Ok(result)
}

#[tokio::main]
async fn main() -> Result<()> {
    let base = required_env("MCPRC_BASE_URL")?;
    let scenario_path = PathBuf::from(required_env("MCPRC_SCENARIO_PATH")?);
    let output_path = PathBuf::from(required_env("MCPRC_RUST_EVIDENCE_OUT")?);
    let sdk_commit = required_env("MCPRC_RUST_SDK_COMMIT")?;
    let scenario: Value = serde_json::from_slice(&tokio::fs::read(scenario_path).await?)?;
    let control_client = reqwest::Client::new();

    control(&control_client, &base, "POST", "/control/reset").await?;
    let transport = StreamableHttpClientTransport::from_uri(format!("{base}/mcp"));
    let client = ClientConfig::new(
        ClientCapabilities::default(),
        Implementation::new("mcp-context-transition-rust", "0.1.0"),
    )
    .serve_with_lifecycle(
        transport,
        ClientLifecycleMode::Auto {
            preferred_versions: vec![ProtocolVersion::V_2026_07_28],
            legacy_version: Some(ProtocolVersion::V_2025_11_25),
        },
    )
    .await?;

    let current_epoch_tool = scenario["current_epoch_tool"]
        .as_str()
        .context("missing current_epoch_tool")?
        .to_owned();
    let fresh_tool = scenario["fresh_tool"]
        .as_str()
        .context("missing fresh_tool")?
        .to_owned();
    let initial_result = client
        .call_tool(CallToolRequestParams::new(current_epoch_tool.clone()))
        .await?;
    let initial = tool_json(initial_result)?;
    if initial["epoch"] != scenario["initial_epoch"] {
        bail!("fixture did not start at the expected epoch");
    }

    let stale_name = scenario["stale_tool"].as_str().context("missing stale_tool")?.to_owned();
    let pending = tokio::spawn(async move {
        let result = client.call_tool(CallToolRequestParams::new(stale_name)).await?;
        Ok::<_, anyhow::Error>((client, result))
    });

    let mut held = false;
    for _ in 0..100 {
        let snapshot = control(&control_client, &base, "GET", "/control/status").await?;
        if snapshot["held"] == true {
            held = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    if !held {
        bail!("fixture did not receive the held tool call");
    }

    let changed = control(&control_client, &base, "POST", "/control/transition").await?;
    if changed["epoch"] != scenario["transition_epoch"] {
        bail!("fixture transition epoch did not match scenario");
    }

    let (client, stale_result) = pending.await??;
    let stale = tool_json(stale_result)?;
    let current_result = client
        .call_tool(CallToolRequestParams::new(current_epoch_tool))
        .await?;
    let current = tool_json(current_result)?;
    let stale_rejected = recipient_epoch_guard(stale, &current["epoch"]).is_err();
    if !stale_rejected {
        bail!("stale result crossed the recipient epoch gate");
    }

    let fresh_result = client
        .call_tool(CallToolRequestParams::new(fresh_tool))
        .await?;
    let fresh = tool_json(fresh_result)?;
    recipient_epoch_guard(fresh, &current["epoch"])
        .map_err(|_| anyhow!("current-epoch result was rejected"))?;
    let fresh_accepted = true;

    client.cancel().await?;
    let evidence = serde_json::json!({
        "status": "PASS",
        "client": "rust",
        "scenario_id": scenario["scenario_id"],
        "sdk_version": "3.16.0",
        "sdk_commit": sdk_commit,
        "protocol_revision": scenario["protocol_revision"],
        "initial_epoch": initial["epoch"],
        "transition_epoch": current["epoch"],
        "stale_result_rejected": stale_rejected,
        "fresh_result_accepted": fresh_accepted,
        "transport": "streamable_http"
    });
    if let Some(parent) = output_path.parent() {
        tokio::fs::create_dir_all(parent).await?;
    }
    tokio::fs::write(
        output_path,
        serde_json::to_vec_pretty(&evidence)?,
    )
    .await?;
    println!("{}", serde_json::to_string(&evidence)?);
    Ok(())
}
