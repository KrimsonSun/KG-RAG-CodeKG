const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");

let output;
let apiProcess = null;
let stableRuntimeRoot = null;

const I18N = {
  en: {
    openWorkspace: "Open a workspace folder before using Adaptive KG.",
    commandFailed: "Adaptive KG command failed",
    graphReady: "Graph ready",
    noGraph: "No graph yet",
    exportReady: "Export ready",
    exportMissing: "Export missing",
    mcpReady: "MCP configured",
    mcpMissing: "MCP not configured",
    project: "Project",
    graphPath: "Graph file",
    exportPath: "Agent export",
    storage: "KG footprint",
    queryBudget: "Query budget",
    contextShare: "of 100M context",
    nodes: "nodes",
    edges: "edges",
    pendingUpdates: "Pending updates",
    linkedRepos: "Repos linked from this workspace",
    availableRepos: "Indexed repos you can link",
    missingRepos: "Missing graph",
    linkRepo: "Choose One Indexed Repo to Link...",
    unlinkRepo: "Remove Selected Repo Link...",
    showLinkedRepos: "Show Linked Repos",
    linkModeHint: "Manual one-way links from this workspace. This is not an all-to-all connection.",
    linkPickerTitle: "Choose one indexed repo to link to this workspace",
    linkPickerPlaceholder: "Pick one repo. Nothing is linked until you choose it.",
    graphGroup: "Graph",
    agentGroup: "Agent MCP",
    maintenanceGroup: "Maintenance",
    noLinkedRepos: "No linked repos yet.",
    noAvailableRepos: "No indexed repos available to link.",
    repoLinkAdded: "Repository link added.",
    repoLinkRemoved: "Repository link removed.",
    missingGraphHint: "Open that repository and run Index Workspace first.",
    indexing: "Building Adaptive KG graph...",
    rebuilding: "Rebuilding Adaptive KG graph...",
    sidebarSubtitle: "Repo memory for coding agents. Index a workspace, inspect graph health, then connect it to your agent through MCP.",
    indexWorkspace: "Index Workspace",
    rebuildWorkspace: "Rebuild Graph",
    queryWorkspace: "Query Workspace Graph",
    openExplorer: "Open Graph Explorer",
    prepareAudit: "Prepare LLM Graph Audit",
    showStatus: "Show Graph Status",
    enableMcp: "Configure Agent MCP",
    uninstallMcp: "Uninstall Agent MCP",
    openProtocol: "Open Agent Protocol",
    reviewUpdates: "Review Pending Updates",
    nodeTypes: "Node types",
    noTypes: "Index the workspace to populate graph types.",
    noWorkspace: "Open a workspace folder to use Adaptive KG.",
    chooseAgent: "Choose an agent MCP config",
    chooseAgentToUninstall: "Choose an agent MCP config to uninstall",
    mcpEnabled: "Adaptive KG MCP configured for {agent}. Restart the agent or open a new session to expose adaptive_kg_* tools.",
    mcpUninstalled: "Adaptive KG MCP removed for {agent}. Restart the agent or open a new session to unload adaptive_kg_* tools.",
    mcpAlreadyConfigured: "Adaptive KG MCP is already configured for {agent}.",
    mcpOtherAgentsConfigured: "Adaptive KG MCP is already configured for {agents}. Configure it for {agent} too?",
    rewriteMcp: "Rewrite Config",
    configureMcp: "Configure",
    configured: "Configured",
    notConfigured: "Not configured",
    rebuildConfirm: "Rebuild the entire Adaptive KG graph for this workspace? This discards the old graph vectors and re-indexes with the current embedding settings.",
    rebuildConfirmAction: "Rebuild Graph",
    mcpWriteFailed: "Could not write MCP config",
    mcpRemoveFailed: "Could not remove MCP config"
  },
  "zh-CN": {
    openWorkspace: "请先打开一个工作区文件夹再使用 Adaptive KG。",
    commandFailed: "Adaptive KG 命令执行失败",
    graphReady: "图已就绪",
    noGraph: "尚未建图",
    exportReady: "导出已就绪",
    exportMissing: "导出缺失",
    mcpReady: "MCP 已配置",
    mcpMissing: "MCP 未配置",
    project: "当前项目",
    graphPath: "图文件",
    exportPath: "Agent 导出",
    storage: "KG 占用",
    queryBudget: "查询预算",
    contextShare: "占 100M 上下文",
    nodes: "节点",
    edges: "边",
    pendingUpdates: "待处理更新",
    linkedRepos: "当前工作区已链接的仓库",
    availableRepos: "可手动链接的已建图仓库",
    missingRepos: "缺失图",
    linkRepo: "选择一个已建图仓库来链接...",
    unlinkRepo: "移除一个仓库链接...",
    showLinkedRepos: "显示已链接仓库",
    linkModeHint: "这是从当前工作区出发的手动单向链接，不是全连接，也不会自动把所有仓库互相连起来。",
    linkPickerTitle: "选择一个已建图仓库链接到当前工作区",
    linkPickerPlaceholder: "只会链接你选中的那个仓库；不选择就不会改动。",
    graphGroup: "图操作",
    agentGroup: "Agent MCP",
    maintenanceGroup: "维护",
    noLinkedRepos: "还没有链接仓库。",
    noAvailableRepos: "暂无可链接的已建图仓库。",
    repoLinkAdded: "仓库链接已添加。",
    repoLinkRemoved: "仓库链接已移除。",
    missingGraphHint: "请打开该仓库并先运行一次索引工作区。",
    indexing: "正在构建 Adaptive KG 图...",
    rebuilding: "正在完整重建 Adaptive KG 图...",
    sidebarSubtitle: "面向编码 Agent 的仓库记忆。先为工作区建图，检查图状态，再通过 MCP 接入你正在用的 Agent。",
    indexWorkspace: "索引工作区",
    rebuildWorkspace: "完整重建图",
    queryWorkspace: "查询工作区图",
    openExplorer: "打开图浏览器",
    prepareAudit: "准备 LLM 图谱审查",
    showStatus: "显示图状态",
    enableMcp: "配置 Agent MCP",
    uninstallMcp: "卸载 Agent MCP",
    openProtocol: "打开 Agent 协议",
    reviewUpdates: "查看待处理更新",
    nodeTypes: "节点类型",
    noTypes: "索引工作区后会显示图类型。",
    noWorkspace: "打开一个工作区文件夹后即可使用 Adaptive KG。",
    chooseAgent: "选择要写入的 Agent MCP 配置",
    chooseAgentToUninstall: "选择要卸载的 Agent MCP 配置",
    mcpEnabled: "已为 {agent} 配置 Adaptive KG MCP。请重启该 Agent 或新开会话，才能暴露 adaptive_kg_* 工具。",
    mcpUninstalled: "已移除 {agent} 的 Adaptive KG MCP。请重启该 Agent 或新开会话，才能卸载 adaptive_kg_* 工具。",
    mcpAlreadyConfigured: "{agent} 已经配置过 Adaptive KG MCP。",
    mcpOtherAgentsConfigured: "当前已经为 {agents} 配置过 Adaptive KG MCP。还要为 {agent} 配置吗？",
    rewriteMcp: "重新写入配置",
    configureMcp: "继续配置",
    configured: "已配置",
    notConfigured: "未配置",
    rebuildConfirm: "要完整重建当前工作区的 Adaptive KG 图吗？这会丢弃旧图向量，并用当前 embedding 设置重新索引。",
    rebuildConfirmAction: "重建整图",
    mcpWriteFailed: "无法写入 MCP 配置",
    mcpRemoveFailed: "无法移除 MCP 配置"
  }
};

function activate(context) {
  output = vscode.window.createOutputChannel("Adaptive KG-RAG");
  context.subscriptions.push(output);
  try {
    stableRuntimeRoot = ensureStableRuntime(context);
  } catch (error) {
    output.appendLine(`Adaptive KG runtime staging failed: ${error.message}`);
  }
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(
      "adaptiveKg.sidebar",
      new AdaptiveKGSidebarProvider()
    )
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("adaptiveKg.indexWorkspace", indexWorkspace),
    vscode.commands.registerCommand("adaptiveKg.rebuildWorkspace", rebuildWorkspace),
    vscode.commands.registerCommand("adaptiveKg.queryWorkspace", queryWorkspace),
    vscode.commands.registerCommand("adaptiveKg.linkRepo", linkRepo),
    vscode.commands.registerCommand("adaptiveKg.unlinkRepo", unlinkRepo),
    vscode.commands.registerCommand("adaptiveKg.showLinkedRepos", showLinkedRepos),
    vscode.commands.registerCommand("adaptiveKg.enableCodexMcp", enableCodexMcp),
    vscode.commands.registerCommand("adaptiveKg.uninstallAgentMcp", uninstallAgentMcp),
    vscode.commands.registerCommand("adaptiveKg.showGraphStatus", showGraphStatus),
    vscode.commands.registerCommand("adaptiveKg.openGraphExplorer", openGraphExplorer),
    vscode.commands.registerCommand("adaptiveKg.prepareGraphAudit", prepareGraphAudit),
    vscode.commands.registerCommand("adaptiveKg.openAgentProtocol", openAgentProtocol),
    vscode.commands.registerCommand("adaptiveKg.reviewPendingUpdates", reviewPendingUpdates),
    vscode.commands.registerCommand("adaptiveKg.startApiServer", startApiServer),
    vscode.commands.registerCommand("adaptiveKg.evaluateLocalModel", evaluateLocalModel)
  );
}

class AdaptiveKGSidebarProvider {
  async resolveWebviewView(webviewView) {
    this.view = webviewView;
    webviewView.webview.options = { enableScripts: true };
    webviewView.webview.onDidReceiveMessage(async (message) => {
      if (!message.command) return;
      await vscode.commands.executeCommand(message.command);
      if (message.refreshAfter) {
        await this.refresh();
      }
    });
    await this.refresh();
  }

  async refresh() {
    if (!this.view) return;
    const workspace = pickWorkspace({ silent: true });
    let status = null;
    if (workspace) {
      status = await requestApi("/v1/status", {
        root: workspace.fsPath
      }) || await runCodeCli(["status", workspace.fsPath, "--json"]);
    }
    const mcpStatus = workspace ? readMcpStatus(workspace.fsPath) : { configured: false };
    this.view.webview.html = renderSidebarHtml(status, Boolean(workspace), mcpStatus);
  }
}

async function indexWorkspace() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const result = await vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title: t("indexing"),
      cancellable: false
    },
    async () => requestApi("/v1/index", {
      root: workspace.fsPath,
      incremental: true,
      agent_export: true
    }) || runCodeCli(["index", workspace.fsPath, "--json"])
  );
  if (!result) return;
  const stats = result.stats;
  output.appendLine(`Indexed ${result.root}`);
  output.appendLine(`nodes=${stats.graph_nodes} edges=${stats.graph_edges}`);
  output.appendLine(`graph=${result.graph_path}`);
  if (result.agent_export) {
    output.appendLine(`agent export=${path.join(workspace.fsPath, ".adaptive_kg")}`);
  }
  output.show(true);
  vscode.window.showInformationMessage(
    `Adaptive KG indexed ${stats.graph_nodes} nodes and ${stats.graph_edges} edges.`
  );
}

async function rebuildWorkspace() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const choice = await vscode.window.showWarningMessage(
    t("rebuildConfirm"),
    { modal: true },
    t("rebuildConfirmAction")
  );
  if (choice !== t("rebuildConfirmAction")) return;

  const result = await vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title: t("rebuilding"),
      cancellable: false
    },
    async () => runCodeCli([
      "index",
      workspace.fsPath,
      "--json",
      "--rebuild",
      "--no-incremental"
    ])
  );
  if (!result) return;
  const stats = result.stats;
  output.appendLine(`Rebuilt ${result.root}`);
  output.appendLine(`nodes=${stats.graph_nodes} edges=${stats.graph_edges}`);
  output.appendLine(`graph=${result.graph_path}`);
  if (result.embedding_profile) {
    output.appendLine(`embedding_profile=${JSON.stringify(result.embedding_profile.active_profile || result.embedding_profile)}`);
  }
  output.show(true);
  vscode.window.showInformationMessage(
    `Adaptive KG rebuilt ${stats.graph_nodes} nodes and ${stats.graph_edges} edges.`
  );
}

async function queryWorkspace() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const query = await vscode.window.showInputBox({
    title: "Adaptive KG query",
    prompt: "Ask where a symbol, behavior, or relationship lives in this workspace.",
    placeHolder: "iter indexable files ignore dirs"
  });
  if (!query) return;

  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const result = await requestApi("/v1/query", {
    root: workspace.fsPath,
    query,
    top_k: config.get("topK", 5),
    hops: config.get("hops", 1),
    max_payload_tokens: config.get("maxPayloadTokens", 12000),
    ensure_indexed: true
  }) || await runCodeCli([
    "query",
    workspace.fsPath,
    query,
    "--json",
    "--top-k",
    String(config.get("topK", 5)),
    "--hops",
    String(config.get("hops", 1)),
    "--max-payload-tokens",
    String(config.get("maxPayloadTokens", 12000))
  ]);
  if (!result) return;

  output.appendLine(`\nQuery: ${query}`);
  for (const hit of result.hits || []) {
    const loc = hit.line ? `${hit.path}:${hit.line}` : hit.path;
    output.appendLine(`${hit.rank}. ${hit.type} ${hit.name} score=${hit.score.toFixed(3)} ${loc}`);
  }
  if (result.subgraph) {
    const nodeCount = result.subgraph.node_count ?? result.subgraph.nodes;
    const edgeCount = result.subgraph.edge_count ?? result.subgraph.edges;
    output.appendLine(`Expanded subgraph: nodes=${nodeCount} edges=${edgeCount}`);
    if (result.subgraph.budget) {
      output.appendLine(
        `Payload budget: estimated_tokens=${result.subgraph.budget.estimated_tokens} ` +
        `max=${result.subgraph.budget.max_payload_tokens}`
      );
    }
  }
  output.show(true);

  const picked = await vscode.window.showQuickPick(
    (result.hits || []).map((hit) => ({
      label: `${hit.type} ${hit.name}`,
      description: hit.score.toFixed(3),
      detail: hit.line ? `${hit.path}:${hit.line}` : hit.path,
      hit
    })),
    { title: "Adaptive KG graph hits", placeHolder: "Open a result" }
  );
  if (picked) {
    await openHit(workspace.fsPath, picked.hit);
  }
}

async function getLinkedReposStatus(workspaceRoot, action = "list", targetRoot = null) {
  const payload = { root: workspaceRoot, action };
  if (targetRoot) payload.target_root = targetRoot;
  const apiResult = await requestApi("/v1/links", payload);
  if (apiResult) return apiResult;
  const args = ["links", action, workspaceRoot, "--json"];
  if (targetRoot) {
    args.splice(3, 0, targetRoot);
  }
  return runCodeCli(args);
}

async function linkRepo() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const L = I18N[getLanguage()];
  const status = await getLinkedReposStatus(workspace.fsPath, "list");
  if (!status) return;
  const candidates = (status.candidates || [])
    .filter((candidate) => !candidate.linked)
    .map((candidate) => ({
      label: candidate.state === "ready" ? `$(link) ${candidate.name}` : `$(warning) ${candidate.name}`,
      description: candidate.state === "ready" ? L.availableRepos : candidate.state,
      detail: candidate.root,
      candidate
    }));
  if (!candidates.length) {
    vscode.window.showInformationMessage(t("noAvailableRepos"));
    return;
  }
  const picked = await vscode.window.showQuickPick(candidates, {
    title: t("linkPickerTitle"),
    placeHolder: t("linkPickerPlaceholder")
  });
  if (!picked) return;
  if (picked.candidate.state !== "ready") {
    vscode.window.showWarningMessage(`${picked.candidate.name}: ${t("missingGraphHint")}`);
    return;
  }
  const result = await getLinkedReposStatus(workspace.fsPath, "add", picked.candidate.root);
  if (!result) return;
  vscode.window.showInformationMessage(t("repoLinkAdded"));
}

async function unlinkRepo() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const status = await getLinkedReposStatus(workspace.fsPath, "status");
  if (!status) return;
  const linked = status.linked || [];
  if (!linked.length) {
    vscode.window.showInformationMessage(t("noLinkedRepos"));
    return;
  }
  const picked = await vscode.window.showQuickPick(
    linked.map((candidate) => ({
      label: `$(debug-disconnect) ${candidate.name}`,
      description: candidate.state,
      detail: candidate.root,
      candidate
    })),
    { title: t("unlinkRepo"), placeHolder: "Choose a linked repository to remove" }
  );
  if (!picked) return;
  const result = await getLinkedReposStatus(workspace.fsPath, "remove", picked.candidate.root);
  if (!result) return;
  vscode.window.showInformationMessage(t("repoLinkRemoved"));
}

async function showLinkedRepos() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const status = await getLinkedReposStatus(workspace.fsPath, "list");
  if (!status) return;
  output.appendLine("\nAdaptive KG linked repositories");
  output.appendLine(`root=${status.root}`);
  output.appendLine(`links=${status.links_path}`);
  output.appendLine(`registry=${status.registry_path}`);
  for (const candidate of status.candidates || []) {
    output.appendLine(
      `${candidate.linked ? "linked" : "available"} ${candidate.state} ${candidate.name} ${candidate.root}`
    );
  }
  output.show(true);
}

async function startApiServer() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  if (apiProcess) {
    vscode.window.showInformationMessage("Adaptive KG API is already running.");
    return;
  }
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const pythonPath = config.get("pythonPath", "python");
  const host = config.get("apiHost", "127.0.0.1");
  const port = config.get("apiPort", 8765);
  const runtime = getPythonRuntime(workspace.fsPath);
  if (!runtime) return;
  const args = pythonModuleArgs("adaptive_kg.coding.cli", [
    "serve",
    "--host",
    host,
    "--port",
    String(port)
  ], runtime.sourceRoot);
  apiProcess = cp.spawn(
    pythonPath,
    args,
    { cwd: runtime.cwd, env: runtime.env }
  );
  contextDisposeProcess(apiProcess);
  apiProcess.stdout.on("data", (chunk) => output.append(chunk.toString()));
  apiProcess.stderr.on("data", (chunk) => output.append(chunk.toString()));
  apiProcess.on("exit", () => {
    apiProcess = null;
  });
  output.appendLine(`Starting Adaptive KG API on http://${host}:${port}`);
  output.show(true);
}

async function enableCodexMcp() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const pythonPath = config.get("pythonPath", "python");
  const runtime = getPythonRuntime(workspace.fsPath);
  if (!runtime) return;
  const pythonPathEnv = path.join(runtime.sourceRoot, "src");
  const mcpArgs = pythonModuleArgs("adaptive_kg.coding.mcp", ["--root", workspace.fsPath], runtime.sourceRoot);
  const server = {
    command: pythonPath,
    args: mcpArgs,
    env: { PYTHONPATH: pythonPathEnv, ...embeddingEnv() }
  };
  const agents = mcpAgentOptions(workspace.fsPath);
  const configuredAgents = agents.filter((agent) => isAgentMcpConfigured(agent));
  const L = I18N[getLanguage()];
  const picked = await vscode.window.showQuickPick(
    agents.map((agent) => ({
      label: agent.label,
      description: `${isAgentMcpConfigured(agent) ? L.configured : L.notConfigured} · ${agent.scope}`,
      detail: agent.configPath,
      agent
    })),
    { title: t("chooseAgent"), placeHolder: "Codex / Claude Code / Cursor / Antigravity / Kimi" }
  );
  if (!picked) return;
  const alreadyConfigured = isAgentMcpConfigured(picked.agent);
  if (alreadyConfigured) {
    const choice = await vscode.window.showInformationMessage(
      t("mcpAlreadyConfigured").replace("{agent}", picked.agent.label),
      t("rewriteMcp")
    );
    if (choice !== t("rewriteMcp")) return;
  } else if (configuredAgents.length) {
    const otherAgents = configuredAgents.map((agent) => agent.label).join(", ");
    const choice = await vscode.window.showWarningMessage(
      t("mcpOtherAgentsConfigured")
        .replace("{agents}", otherAgents)
        .replace("{agent}", picked.agent.label),
      t("configureMcp")
    );
    if (choice !== t("configureMcp")) return;
  }

  try {
    const configPath = writeMcpConfig(picked.agent, server);
    const instructionPaths = writeAgentInstructions(workspace.fsPath, picked.agent);
    output.appendLine(`Wrote ${picked.agent.label} MCP config: ${configPath}`);
    for (const instructionPath of instructionPaths) {
      output.appendLine(`Wrote ${picked.agent.label} repo-memory instruction: ${instructionPath}`);
    }
    output.appendLine(`Adaptive KG MCP PYTHONPATH=${pythonPathEnv}`);
    output.appendLine("Adaptive KG MCP uses the host agent session; no model API key is required.");
    output.show(true);
    vscode.window.showInformationMessage(t("mcpEnabled").replace("{agent}", picked.agent.label));
  } catch (error) {
    vscode.window.showErrorMessage(`${t("mcpWriteFailed")}: ${error.message}`);
  }
}

async function uninstallAgentMcp() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const agents = mcpAgentOptions(workspace.fsPath);
  const configuredAgents = agents.filter((agent) => isAgentMcpConfigured(agent) || hasAgentInstructions(workspace.fsPath, agent));
  if (!configuredAgents.length) {
    vscode.window.showInformationMessage(t("mcpMissing"));
    return;
  }
  const picked = await vscode.window.showQuickPick(
    [
      {
        label: "All configured agents",
        description: "Remove Adaptive KG MCP from every configured target",
        detail: configuredAgents.map((agent) => agent.label).join(", "),
        allAgents: configuredAgents
      },
      ...configuredAgents.map((agent) => ({
      label: agent.label,
      description: agent.scope,
      detail: agent.configPath,
      agent
      }))
    ],
    { title: t("chooseAgentToUninstall"), placeHolder: "Codex / Claude Code / Cursor / Antigravity" }
  );
  if (!picked) return;
  try {
    const targets = picked.allAgents || [picked.agent];
    for (const agent of targets) {
      const removedConfig = removeMcpConfig(agent);
      const removedInstructions = removeAgentInstructions(workspace.fsPath, agent);
      if (removedConfig) {
        output.appendLine(`Removed ${agent.label} MCP config: ${agent.configPath}`);
      }
      for (const instructionPath of removedInstructions) {
        output.appendLine(`Removed ${agent.label} repo-memory instruction: ${instructionPath}`);
      }
    }
    output.show(true);
    vscode.window.showInformationMessage(
      t("mcpUninstalled").replace("{agent}", picked.allAgents ? "all configured agents" : picked.agent.label)
    );
  } catch (error) {
    vscode.window.showErrorMessage(`${t("mcpRemoveFailed")}: ${error.message}`);
  }
}

async function showGraphStatus() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const result = await requestApi("/v1/status", {
    root: workspace.fsPath
  }) || await runCodeCli(["status", workspace.fsPath, "--json"]);
  if (!result) return;
  const summary = result.summary || {};
  const nodeTypes = summary.node_types || {};
  output.appendLine("\nAdaptive KG status");
  output.appendLine(`root=${result.root}`);
  output.appendLine(`graph_exists=${result.graph_exists} graph=${result.graph_path}`);
  output.appendLine(`nodes=${summary.nodes ?? 0} edges=${summary.edges ?? 0}`);
  output.appendLine(`pending_updates=${result.pending_updates ?? 0}`);
  output.appendLine(`agent_export=${result.agent_export_exists ? "ready" : "missing"} ${result.agent_export_dir}`);
  for (const [type, count] of Object.entries(nodeTypes).sort()) {
    output.appendLine(`  ${type}: ${count}`);
  }
  output.show(true);
  vscode.window.showInformationMessage(
    `Adaptive KG: ${summary.nodes ?? 0} nodes, ${summary.edges ?? 0} edges, ${result.pending_updates ?? 0} pending updates.`
  );
}

async function prepareGraphAudit() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const result = await requestApi("/v1/graph_audit", {
    root: workspace.fsPath
  }) || await runCodeCli(["graph-audit", workspace.fsPath, "--json"]);
  if (!result) return;
  const body = [
    "# Adaptive KG LLM Graph Audit",
    "",
    "This document was generated locally. No model API call has been made by this command.",
    "Review or paste the prompt below into the coding agent/model you trust.",
    "",
    "## Audit Prompt",
    "",
    "```text",
    result.llm_review_prompt || "",
    "```",
    "",
    "## Audit Packet",
    "",
    "```json",
    JSON.stringify(result, null, 2),
    "```",
    "",
  ].join("\n");
  const doc = await vscode.workspace.openTextDocument({
    content: body,
    language: "markdown"
  });
  await vscode.window.showTextDocument(doc, { preview: false });
}

async function openGraphExplorer() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const graphDir = path.join(workspace.fsPath, ".adaptive_kg");
  const nodesPath = path.join(graphDir, "nodes.jsonl");
  const edgesPath = path.join(graphDir, "edges.jsonl");
  if (!fs.existsSync(nodesPath) || !fs.existsSync(edgesPath)) {
    const choice = await vscode.window.showWarningMessage(
      "Adaptive KG graph export does not exist yet. Index the workspace first?",
      "Index Workspace"
    );
    if (choice === "Index Workspace") {
      await indexWorkspace();
    }
  }
  if (!fs.existsSync(nodesPath) || !fs.existsSync(edgesPath)) {
    return;
  }

  const nodes = readJsonl(nodesPath);
  const edges = readJsonl(edgesPath);
  const panel = vscode.window.createWebviewPanel(
    "adaptiveKgGraphExplorer",
    "Adaptive KG Graph Explorer",
    vscode.ViewColumn.Beside,
    { enableScripts: true }
  );
  panel.webview.html = renderGraphExplorerHtml(nodes, edges);
  panel.webview.onDidReceiveMessage(async (message) => {
    if (message.command !== "openNode" || !message.node) return;
    const node = message.node;
    if (!node.path) return;
    await openHit(workspace.fsPath, {
      path: node.path,
      line: node.start || node.line
    });
  });
}

async function openAgentProtocol() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const protocolPath = path.join(workspace.fsPath, ".adaptive_kg", "AGENT_PROTOCOL.md");
  if (!fs.existsSync(protocolPath)) {
    const choice = await vscode.window.showWarningMessage(
      "Adaptive KG agent protocol does not exist yet. Index the workspace first?",
      "Index Workspace"
    );
    if (choice === "Index Workspace") {
      await indexWorkspace();
    }
  }
  if (fs.existsSync(protocolPath)) {
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(protocolPath));
    await vscode.window.showTextDocument(doc);
  }
}

async function reviewPendingUpdates() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const result = await requestApi("/v1/pending_updates", {
    root: workspace.fsPath,
    limit: 100
  }) || await runCodeCli(["pending-updates", workspace.fsPath, "--json", "--limit", "100"]);
  if (!result) return;
  if (!result.updates || result.updates.length === 0) {
    vscode.window.showInformationMessage("Adaptive KG has no pending graph updates.");
    return;
  }
  const picked = await vscode.window.showQuickPick(
    result.updates.map((update, index) => ({
      label: `${index + 1}. ${update.op || "update"}`,
      description: update.path || update.evidence || update.type || "",
      detail: JSON.stringify(update),
      update
    })),
    { title: "Adaptive KG pending updates", placeHolder: "Select an update to copy details into the output" }
  );
  if (picked) {
    output.appendLine("\nPending Adaptive KG update");
    output.appendLine(JSON.stringify(picked.update, null, 2));
    output.show(true);
  }
}

async function evaluateLocalModel() {
  const workspace = pickWorkspace();
  if (!workspace) return;
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const model = await vscode.window.showInputBox({
    title: "Adaptive KG local model",
    prompt: "Ollama-compatible model name. Start small for smoke tests.",
    value: config.get("localModel", "qwen3:8b")
  });
  if (!model) return;

  const args = [
    "-m",
    "scripts.evaluate_local_llm",
    workspace.fsPath,
    "--model",
    model
  ];
  await runPython(args, { parseJson: false });
}

function upsertTomlSection(existing, sectionName, replacement) {
  const header = `[${sectionName}]`;
  if (!existing.trim()) {
    return replacement;
  }
  const lines = existing.split(/\r?\n/);
  const start = lines.findIndex((line) => line.trim() === header);
  if (start === -1) {
    const suffix = existing.endsWith("\n") ? "" : "\n";
    return `${existing}${suffix}\n${replacement}`;
  }
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    const trimmed = lines[i].trim();
    if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
      end = i;
      break;
    }
  }
  const before = lines.slice(0, start).join("\n").trimEnd();
  const after = lines.slice(end).join("\n").trimStart();
  return [before, replacement.trimEnd(), after].filter(Boolean).join("\n\n") + "\n";
}

async function runCodeCli(extraArgs) {
  return runPython(["-m", "adaptive_kg.coding.cli", ...extraArgs], { parseJson: true });
}

function runPython(args, options) {
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const pythonPath = config.get("pythonPath", "python");
  const workspace = pickWorkspace({ silent: true });
  const runtime = getPythonRuntime(workspace?.fsPath);
  if (!runtime) return Promise.resolve(null);
  const actualArgs = maybeBootstrapAdaptiveKgArgs(args, runtime.sourceRoot);

  output.appendLine(`\n$ ${pythonPath} ${actualArgs.join(" ")}`);
  output.appendLine(`cwd=${runtime.cwd}`);
  output.appendLine(`PYTHONPATH=${runtime.env.PYTHONPATH || ""}`);
  output.show(true);

  return new Promise((resolve) => {
    cp.execFile(
      pythonPath,
      actualArgs,
      {
        cwd: runtime.cwd,
        env: runtime.env,
        maxBuffer: 20 * 1024 * 1024
      },
      (error, stdout, stderr) => {
        if (stderr) output.append(stderr);
        if (stdout && !options.parseJson) output.append(stdout);
        if (error) {
          vscode.window.showErrorMessage(`${t("commandFailed")}: ${error.message}`);
          resolve(null);
          return;
        }
        if (!options.parseJson) {
          resolve(stdout);
          return;
        }
        try {
          resolve(JSON.parse(stdout));
        } catch (parseError) {
          output.appendLine(stdout);
          vscode.window.showErrorMessage(`Adaptive KG returned invalid JSON: ${parseError.message}`);
          resolve(null);
        }
      }
    );
  });
}

function requestApi(endpoint, payload) {
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  if (!config.get("useApiServer", true)) {
    return Promise.resolve(null);
  }
  const host = config.get("apiHost", "127.0.0.1");
  const port = config.get("apiPort", 8765);
  const body = JSON.stringify(payload);
  const options = {
    hostname: host,
    port,
    path: endpoint,
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(body)
    },
    timeout: 1000
  };
  return new Promise((resolve) => {
    const req = http.request(options, (res) => {
      let data = "";
      res.on("data", (chunk) => {
        data += chunk;
      });
      res.on("end", () => {
        if (res.statusCode < 200 || res.statusCode >= 300) {
          resolve(null);
          return;
        }
        try {
          resolve(JSON.parse(data));
        } catch {
          resolve(null);
        }
      });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => {
      req.destroy();
      resolve(null);
    });
    req.write(body);
    req.end();
  });
}

function readJsonl(filePath) {
  return fs.readFileSync(filePath, "utf8")
    .split(/\r?\n/)
    .filter((line) => line.trim())
    .map((line) => JSON.parse(line));
}

function renderGraphExplorerHtml(nodes, edges) {
  const safeNodes = JSON.stringify(nodes).replace(/</g, "\\u003c");
  const safeEdges = JSON.stringify(edges).replace(/</g, "\\u003c");
  const typeCounts = nodes.reduce((acc, node) => {
    acc[node.type] = (acc[node.type] || 0) + 1;
    return acc;
  }, {});
  const typeChips = Object.entries(typeCounts)
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([type, count]) => `<button class="chip" data-type="${escapeHtml(type)}">${escapeHtml(type)} ${count}</button>`)
    .join("");
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Adaptive KG Graph Explorer</title>
  <style>
    :root {
      --bg: #10130f;
      --panel: #181d16;
      --panel-2: #202719;
      --text: #eef2dc;
      --muted: #aeb79a;
      --line: #37422d;
      --accent: #c7f36b;
      --accent-2: #72d6a1;
      --warn: #ffd37a;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      color: var(--text);
      background:
        radial-gradient(circle at top left, rgba(199, 243, 107, 0.16), transparent 34rem),
        linear-gradient(135deg, #0d110c, #151912 45%, #0e120f);
      font-family: ui-sans-serif, "SF Pro Display", "Avenir Next", sans-serif;
    }
    header {
      padding: 22px 24px 12px;
      border-bottom: 1px solid rgba(199, 243, 107, 0.18);
    }
    h1 { margin: 0 0 6px; font-size: 24px; letter-spacing: -0.03em; }
    .subtitle { color: var(--muted); font-size: 13px; }
    .toolbar {
      display: grid;
      grid-template-columns: minmax(220px, 1fr) 160px 120px;
      gap: 10px;
      padding: 16px 24px;
    }
    input, select {
      width: 100%;
      color: var(--text);
      background: rgba(24, 29, 22, 0.92);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 10px 12px;
      outline: none;
    }
    input:focus, select:focus { border-color: var(--accent); }
    .chips {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      padding: 0 24px 14px;
    }
    .chip {
      color: var(--text);
      background: rgba(32, 39, 25, 0.88);
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 6px 10px;
      cursor: pointer;
    }
    .chip:hover, .chip.active { border-color: var(--accent); color: var(--accent); }
    main {
      display: grid;
      grid-template-columns: minmax(280px, 1.25fr) minmax(260px, 0.75fr);
      gap: 14px;
      padding: 0 24px 24px;
    }
    section {
      min-height: 360px;
      background: rgba(24, 29, 22, 0.78);
      border: 1px solid rgba(199, 243, 107, 0.14);
      border-radius: 18px;
      overflow: hidden;
      box-shadow: 0 18px 60px rgba(0, 0, 0, 0.24);
    }
    .section-title {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      padding: 13px 15px;
      background: rgba(32, 39, 25, 0.82);
      border-bottom: 1px solid var(--line);
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }
    .list { max-height: calc(100vh - 240px); overflow: auto; }
    .node {
      padding: 13px 15px;
      border-bottom: 1px solid rgba(55, 66, 45, 0.55);
      cursor: pointer;
    }
    .node:hover { background: rgba(199, 243, 107, 0.06); }
    .node.selected { background: rgba(114, 214, 161, 0.12); }
    .node-title { display: flex; align-items: center; gap: 8px; font-weight: 700; }
    .badge {
      display: inline-flex;
      border: 1px solid rgba(199, 243, 107, 0.4);
      border-radius: 999px;
      color: var(--accent);
      font-size: 11px;
      padding: 2px 7px;
      white-space: nowrap;
    }
    .path { color: var(--muted); font-size: 12px; margin-top: 5px; overflow-wrap: anywhere; }
    .desc { color: #d7ddc8; font-size: 12px; line-height: 1.45; margin-top: 8px; white-space: pre-wrap; }
    .edge {
      padding: 12px 14px;
      border-bottom: 1px solid rgba(55, 66, 45, 0.55);
      font-size: 12px;
    }
    .edge-type { color: var(--warn); font-weight: 700; }
    .empty { padding: 24px; color: var(--muted); }
    @media (max-width: 820px) {
      .toolbar, main { grid-template-columns: 1fr; }
      .list { max-height: none; }
    }
  </style>
</head>
<body>
  <header>
    <h1>Adaptive KG Graph Explorer</h1>
    <div class="subtitle"><span id="summary"></span></div>
  </header>
  <div class="toolbar">
    <input id="search" placeholder="Search symbol, file, path, type..." autofocus>
    <select id="typeFilter"><option value="">All node types</option></select>
    <select id="edgeFilter"><option value="">All edges</option></select>
  </div>
  <div class="chips">${typeChips}</div>
  <main>
    <section>
      <div class="section-title"><span>Nodes</span><span id="nodeCount"></span></div>
      <div class="list" id="nodes"></div>
    </section>
    <section>
      <div class="section-title"><span>Related Edges</span><span id="edgeCount"></span></div>
      <div class="list" id="edges"></div>
    </section>
  </main>
  <script>
    const vscode = acquireVsCodeApi();
    const nodes = ${safeNodes};
    const edges = ${safeEdges};
    let selected = null;
    let activeType = "";
    const byExternal = new Map(nodes.map(node => [node.external_id, node]));
    const typeFilter = document.getElementById("typeFilter");
    const edgeFilter = document.getElementById("edgeFilter");
    const search = document.getElementById("search");
    const nodeList = document.getElementById("nodes");
    const edgeList = document.getElementById("edges");

    document.getElementById("summary").textContent = nodes.length + " nodes, " + edges.length + " edges";
    for (const type of [...new Set(nodes.map(node => node.type))].sort()) {
      typeFilter.append(new Option(type, type));
    }
    for (const type of [...new Set(edges.map(edge => edge.type))].sort()) {
      edgeFilter.append(new Option(type, type));
    }
    for (const chip of document.querySelectorAll(".chip")) {
      chip.addEventListener("click", () => {
        activeType = activeType === chip.dataset.type ? "" : chip.dataset.type;
        typeFilter.value = activeType;
        for (const item of document.querySelectorAll(".chip")) {
          item.classList.toggle("active", item.dataset.type === activeType);
        }
        render();
      });
    }
    search.addEventListener("input", render);
    typeFilter.addEventListener("change", () => {
      activeType = typeFilter.value;
      for (const item of document.querySelectorAll(".chip")) {
        item.classList.toggle("active", item.dataset.type === activeType);
      }
      render();
    });
    edgeFilter.addEventListener("change", render);

    function render() {
      const query = search.value.trim().toLowerCase();
      const type = typeFilter.value;
      const visible = nodes.filter(node => {
        if (type && node.type !== type) return false;
        if (!query) return true;
        return [node.name, node.path, node.type, node.external_id, node.description]
          .filter(Boolean)
          .some(value => String(value).toLowerCase().includes(query));
      }).slice(0, 250);
      document.getElementById("nodeCount").textContent = visible.length + " shown";
      nodeList.innerHTML = visible.map(nodeTemplate).join("") || '<div class="empty">No matching nodes.</div>';
      for (const el of nodeList.querySelectorAll(".node")) {
        el.addEventListener("click", () => {
          selected = nodes.find(node => node.id === el.dataset.id);
          vscode.postMessage({ command: "openNode", node: selected });
          renderEdges();
          for (const item of nodeList.querySelectorAll(".node")) {
            item.classList.toggle("selected", item.dataset.id === el.dataset.id);
          }
        });
      }
      if (!selected && visible.length) selected = visible[0];
      renderEdges();
    }

    function renderEdges() {
      const edgeType = edgeFilter.value;
      const related = selected
        ? edges.filter(edge => {
            const touches = edge.src_external_id === selected.external_id || edge.dst_external_id === selected.external_id;
            return touches && (!edgeType || edge.type === edgeType);
          }).slice(0, 150)
        : [];
      document.getElementById("edgeCount").textContent = related.length + " shown";
      edgeList.innerHTML = related.map(edgeTemplate).join("") || '<div class="empty">Select a node to inspect related edges.</div>';
    }

    function nodeTemplate(node) {
      const loc = node.path ? node.path + (node.start ? ":" + node.start : "") : "";
      const desc = (node.description || "").slice(0, 360);
      return '<div class="node" data-id="' + esc(node.id) + '">' +
        '<div class="node-title"><span class="badge">' + esc(node.type) + '</span><span>' + esc(node.name) + '</span></div>' +
        '<div class="path">' + esc(loc || node.external_id || "") + '</div>' +
        '<div class="desc">' + esc(desc) + '</div>' +
      '</div>';
    }

    function edgeTemplate(edge) {
      const src = byExternal.get(edge.src_external_id);
      const dst = byExternal.get(edge.dst_external_id);
      return '<div class="edge">' +
        '<div><span class="edge-type">' + esc(edge.type) + '</span></div>' +
        '<div>' + esc(edge.src_name || edge.src_external_id || "") + ' → ' + esc(edge.dst_name || edge.dst_external_id || "") + '</div>' +
        '<div class="path">' + esc((src && src.path) || "") + ' ' + esc((dst && dst.path) || "") + '</div>' +
      '</div>';
    }

    function esc(value) {
      return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[char]));
    }

    render();
  </script>
</body>
</html>`;
}

function renderSidebarHtml(status, hasWorkspace, mcpStatus) {
  const L = I18N[getLanguage()];
  const summary = status?.summary || {};
  const nodeTypes = summary.node_types || {};
  const typeRows = Object.entries(nodeTypes)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8)
    .map(([type, count]) => `<div class="row"><span>${escapeHtml(type)}</span><strong>${count}</strong></div>`)
    .join("");
  const graphReady = Boolean(status?.graph_exists);
  const exportReady = Boolean(status?.agent_export_exists);
  const mcpReady = Boolean(mcpStatus?.configured);
  const mcpLabel = mcpReady && mcpStatus?.configuredAgents?.length
    ? `${L.mcpReady}: ${mcpStatus.configuredAgents.join(", ")}`
    : (mcpReady ? L.mcpReady : L.mcpMissing);
  const storage = status?.storage_profile || {};
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const queryBudget = config.get("maxPayloadTokens", status?.query_defaults?.max_payload_tokens || 12000);
  const root = status?.root || "";
  const projectName = root ? path.basename(root) : "";
  const links = status?.links || {};
  const linkedRepoRows = renderRepoRows(links.linked || [], "linked");
  const availableRepoRows = renderRepoRows(links.available || [], "available");
  const missingRepoRows = renderRepoRows(links.missing || [], "missing");
  const linkedCount = (links.linked || []).length;
  const availableCount = (links.available || []).length;
  const missingCount = (links.missing || []).length;
  return `<!doctype html>
<html lang="${getLanguage()}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    :root {
      --bg: #10130f;
      --panel: #1a2016;
      --line: #37422d;
      --text: #eef2dc;
      --muted: #aeb79a;
      --accent: #c7f36b;
      --accent-soft: rgba(199, 243, 107, 0.12);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 14px;
      color: var(--text);
      background: linear-gradient(180deg, rgba(199, 243, 107, 0.08), transparent 180px);
      font-family: ui-sans-serif, "SF Pro Display", "Avenir Next", sans-serif;
    }
    h2 {
      margin: 0 0 6px;
      font-size: 18px;
      letter-spacing: -0.02em;
    }
    .muted { color: var(--muted); font-size: 12px; line-height: 1.45; }
    .project-name {
      margin-top: 10px;
      font-size: 16px;
      font-weight: 800;
      color: var(--accent);
      overflow-wrap: anywhere;
    }
    .pathline {
      margin-top: 4px;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.35;
      overflow-wrap: anywhere;
    }
    .card {
      margin-top: 12px;
      padding: 12px;
      border: 1px solid var(--line);
      border-radius: 14px;
      background: rgba(26, 32, 22, 0.72);
    }
    .metric {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
      margin-top: 10px;
    }
    .metric div {
      padding: 10px;
      border-radius: 12px;
      background: var(--accent-soft);
    }
    .metric strong {
      display: block;
      color: var(--accent);
      font-size: 20px;
      line-height: 1;
      margin-bottom: 4px;
    }
    .pill {
      display: inline-flex;
      margin: 8px 6px 0 0;
      padding: 4px 8px;
      border: 1px solid var(--line);
      border-radius: 999px;
      color: var(--muted);
      font-size: 11px;
    }
    .pill.ready { color: var(--accent); border-color: rgba(199, 243, 107, 0.45); }
    button {
      width: 100%;
      margin-top: 8px;
      padding: 9px 10px;
      color: var(--text);
      background: #202719;
      border: 1px solid var(--line);
      border-radius: 11px;
      cursor: pointer;
      text-align: left;
    }
    button:hover {
      border-color: var(--accent);
      color: var(--accent);
    }
    .primary {
      background: linear-gradient(135deg, rgba(199, 243, 107, 0.20), rgba(114, 214, 161, 0.12));
      border-color: rgba(199, 243, 107, 0.45);
    }
    .row {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      padding: 5px 0;
      color: var(--muted);
      border-bottom: 1px solid rgba(55, 66, 45, 0.45);
      font-size: 12px;
    }
    .row strong { color: var(--text); }
    details {
      margin-top: 12px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: rgba(26, 32, 22, 0.72);
      overflow: hidden;
    }
    summary {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 10px 12px;
      cursor: pointer;
      color: var(--text);
      font-weight: 700;
      list-style: none;
    }
    summary::-webkit-details-marker { display: none; }
    summary::after {
      content: "⌄";
      color: var(--muted);
      font-size: 14px;
    }
    details[open] summary::after { content: "⌃"; }
    .actions {
      display: grid;
      grid-template-columns: 1fr;
      gap: 7px;
      padding: 0 10px 10px;
    }
    .repo-list {
      padding: 0 10px 10px;
    }
    .repo-item {
      padding: 8px 0;
      border-top: 1px solid rgba(55, 66, 45, 0.45);
    }
    .repo-title {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      font-weight: 700;
    }
    .repo-state {
      color: var(--accent);
      white-space: nowrap;
    }
    .repo-state.missing { color: #ffd37a; }
    .repo-path {
      margin-top: 3px;
      color: var(--muted);
      font-size: 10px;
      line-height: 1.35;
      overflow-wrap: anywhere;
    }
    .empty {
      padding: 8px 0;
      color: var(--muted);
      font-size: 12px;
    }
    .hint {
      margin: 0 0 10px;
      padding: 8px 9px;
      color: var(--muted);
      background: rgba(199, 243, 107, 0.08);
      border: 1px solid rgba(199, 243, 107, 0.18);
      border-radius: 8px;
      font-size: 11px;
      line-height: 1.35;
    }
  </style>
</head>
<body>
  <h2>Adaptive KG</h2>
  <div class="muted">${escapeHtml(L.sidebarSubtitle)}</div>
  ${hasWorkspace ? `
    <div class="card">
      <div class="muted">${escapeHtml(L.project)}</div>
      <div class="project-name">${escapeHtml(projectName || root || "Workspace")}</div>
      <div class="pathline">${escapeHtml(root)}</div>
    </div>
    <div class="card">
      <span class="pill ${graphReady ? "ready" : ""}">${graphReady ? escapeHtml(L.graphReady) : escapeHtml(L.noGraph)}</span>
      <span class="pill ${exportReady ? "ready" : ""}">${exportReady ? escapeHtml(L.exportReady) : escapeHtml(L.exportMissing)}</span>
      <span class="pill ${mcpReady ? "ready" : ""}" title="${escapeHtml(mcpStatus?.configPath || "")}">${escapeHtml(mcpLabel)}</span>
      <div class="metric">
        <div><strong>${summary.nodes ?? 0}</strong><span class="muted">${escapeHtml(L.nodes)}</span></div>
        <div><strong>${summary.edges ?? 0}</strong><span class="muted">${escapeHtml(L.edges)}</span></div>
      </div>
      <div class="muted" style="margin-top:10px;">${escapeHtml(L.pendingUpdates)}: ${status?.pending_updates ?? 0}</div>
    </div>
    <div class="card">
      <div class="muted" style="margin-bottom:6px;">${escapeHtml(L.storage)}</div>
      <div class="row"><span>graph.pkl</span><strong>${escapeHtml(formatMiB(storage.graph_pickle_mib))}</strong></div>
      <div class="row"><span>agent export</span><strong>${escapeHtml(formatMiB(storage.agent_export_mib))}</strong></div>
      <div class="row"><span>export tokens</span><strong>${escapeHtml(formatTokens(storage.agent_export_est_tokens))}</strong></div>
      <div class="row"><span>${escapeHtml(L.contextShare)}</span><strong>${escapeHtml(formatPercent(storage.context_window_percent))}</strong></div>
      <div class="row"><span>${escapeHtml(L.queryBudget)}</span><strong>${escapeHtml(formatTokens(queryBudget))}</strong></div>
      <div class="pathline">${escapeHtml(L.graphPath)}: ${escapeHtml(status?.graph_path || "")}</div>
      <div class="pathline">${escapeHtml(L.exportPath)}: ${escapeHtml(status?.agent_export_dir || "")}</div>
    </div>
    <details open>
      <summary>${escapeHtml(L.graphGroup)}</summary>
      <div class="actions">
        <button class="primary" data-command="adaptiveKg.indexWorkspace" data-refresh="true">${escapeHtml(L.indexWorkspace)}</button>
        <button data-command="adaptiveKg.rebuildWorkspace" data-refresh="true">${escapeHtml(L.rebuildWorkspace)}</button>
        <button data-command="adaptiveKg.queryWorkspace">${escapeHtml(L.queryWorkspace)}</button>
        <button data-command="adaptiveKg.openGraphExplorer">${escapeHtml(L.openExplorer)}</button>
        <button data-command="adaptiveKg.prepareGraphAudit">${escapeHtml(L.prepareAudit)}</button>
        <button data-command="adaptiveKg.showGraphStatus" data-refresh="true">${escapeHtml(L.showStatus)}</button>
      </div>
    </details>
    <details open>
      <summary>${escapeHtml(L.linkedRepos)} (${linkedCount})</summary>
      <div class="actions">
        <button class="primary" data-command="adaptiveKg.linkRepo" data-refresh="true">${escapeHtml(L.linkRepo)}</button>
        <button data-command="adaptiveKg.unlinkRepo" data-refresh="true">${escapeHtml(L.unlinkRepo)}</button>
        <button data-command="adaptiveKg.showLinkedRepos" data-refresh="true">${escapeHtml(L.showLinkedRepos)}</button>
      </div>
      <div class="repo-list">
        <div class="hint">${escapeHtml(L.linkModeHint)}</div>
        <div class="muted">${escapeHtml(L.linkedRepos)} (${linkedCount})</div>
        ${linkedRepoRows || `<div class="empty">${escapeHtml(L.noLinkedRepos)}</div>`}
        <div class="muted" style="margin-top:8px;">${escapeHtml(L.availableRepos)} (${availableCount})</div>
        ${availableRepoRows || `<div class="empty">${escapeHtml(L.noAvailableRepos)}</div>`}
        ${missingRepoRows ? `<div class="muted" style="margin-top:8px;">${escapeHtml(L.missingRepos)} (${missingCount})</div>${missingRepoRows}` : ""}
      </div>
    </details>
    <details>
      <summary>${escapeHtml(L.agentGroup)}</summary>
      <div class="actions">
        <button data-command="adaptiveKg.enableCodexMcp" data-refresh="true">${escapeHtml(L.enableMcp)}</button>
        <button data-command="adaptiveKg.uninstallAgentMcp" data-refresh="true">${escapeHtml(L.uninstallMcp)}</button>
        <button data-command="adaptiveKg.openAgentProtocol">${escapeHtml(L.openProtocol)}</button>
      </div>
    </details>
    <details>
      <summary>${escapeHtml(L.maintenanceGroup)}</summary>
      <div class="actions">
        <button data-command="adaptiveKg.reviewPendingUpdates" data-refresh="true">${escapeHtml(L.reviewUpdates)}</button>
        <button data-command="adaptiveKg.startApiServer">Start API Server</button>
        <button data-command="adaptiveKg.evaluateLocalModel">Evaluate Local Model</button>
      </div>
    </details>
    <div class="card">
      <div class="muted" style="margin-bottom:6px;">${escapeHtml(L.nodeTypes)}</div>
      ${typeRows || `<div class="muted">${escapeHtml(L.noTypes)}</div>`}
    </div>
  ` : `
    <div class="card">
      <div class="muted">${escapeHtml(L.noWorkspace)}</div>
    </div>
  `}
  <script>
    const vscode = acquireVsCodeApi();
    for (const button of document.querySelectorAll("button[data-command]")) {
      button.addEventListener("click", () => {
        vscode.postMessage({
          command: button.dataset.command,
          refreshAfter: button.dataset.refresh === "true"
        });
      });
    }
  </script>
</body>
</html>`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[char]));
}

function renderRepoRows(repos, className) {
  return repos.map((repo) => {
    const stateClass = repo.state === "ready" ? "" : " missing";
    const label = repo.linked ? "linked" : repo.state;
    return `
      <div class="repo-item">
        <div class="repo-title">
          <span>${escapeHtml(repo.name || path.basename(repo.root || ""))}</span>
          <span class="repo-state${stateClass}">${escapeHtml(label)}</span>
        </div>
        <div class="repo-path">${escapeHtml(repo.root || "")}</div>
      </div>
    `;
  }).join("");
}

function t(key) {
  return I18N[getLanguage()][key] || I18N.en[key] || key;
}

function getLanguage() {
  const configured = vscode.workspace.getConfiguration("adaptiveKg").get("language", "auto");
  if (configured && configured !== "auto") {
    return configured;
  }
  const vscodeLanguage = String(vscode.env.language || "").toLowerCase();
  return vscodeLanguage.startsWith("zh") ? "zh-CN" : "en";
}

function mcpAgentOptions(workspaceRoot) {
  return [
    {
      id: "codex-user",
      label: "Codex (user/global)",
      scope: "user ~/.codex/config.toml · recommended",
      configPath: path.join(userHomeDir(), ".codex", "config.toml"),
      format: "codexToml",
      instructionFiles: [path.join(workspaceRoot, "AGENTS.md")]
    },
    {
      id: "claude-code",
      label: "Claude Code",
      scope: "project .mcp.json",
      configPath: path.join(workspaceRoot, ".mcp.json"),
      format: "mcpJson",
      instructionFiles: [path.join(workspaceRoot, "CLAUDE.md")]
    },
    {
      id: "cursor-user",
      label: "Cursor (user/global)",
      scope: "user ~/.cursor/mcp.json",
      configPath: path.join(userHomeDir(), ".cursor", "mcp.json"),
      format: "mcpJson",
      instructionFiles: [path.join(workspaceRoot, ".cursor", "rules", "adaptive-kg-rag.mdc")]
    },
    {
      id: "antigravity",
      label: "Antigravity (user/global)",
      scope: "user ~/.gemini/antigravity/mcp_config.json",
      configPath: path.join(userHomeDir(), ".gemini", "antigravity", "mcp_config.json"),
      format: "mcpJson",
      instructionFiles: [path.join(workspaceRoot, "GEMINI.md")]
    },
    {
      // Kimi CLI: https://moonshotai.github.io/kimi-cli/en/customization/mcp.html
      // Standard mcpServers JSON at ~/.kimi/mcp.json. No project instruction-file
      // convention is documented, so the MCP server's own initialize instructions
      // are what steer the agent toward the graph.
      id: "kimi-cli",
      label: "Kimi CLI (user/global)",
      scope: "user ~/.kimi/mcp.json",
      configPath: path.join(userHomeDir(), ".kimi", "mcp.json"),
      format: "mcpJson",
      instructionFiles: []
    },
    {
      // Kimi Code CLI uses $KIMI_CODE_HOME/mcp.json (default ~/.kimi-code/mcp.json).
      id: "kimi-code",
      label: "Kimi Code (user/global)",
      scope: "user ~/.kimi-code/mcp.json",
      configPath: path.join(
        process.env.KIMI_CODE_HOME || path.join(userHomeDir(), ".kimi-code"),
        "mcp.json"
      ),
      format: "mcpJson",
      instructionFiles: []
    }
  ];
}

const AGENT_INSTRUCTION_START = "<!-- ADAPTIVE_KG_AGENT_INSTRUCTIONS_START -->";
const AGENT_INSTRUCTION_END = "<!-- ADAPTIVE_KG_AGENT_INSTRUCTIONS_END -->";

const AGENT_INSTRUCTION_BODY = `When Adaptive KG MCP tools are available, use them as the default repo-memory path. Do not wait for the user to explicitly ask for repo memory.

- At the start of repository-understanding, architecture, navigation, debugging, review, or change-planning tasks, call \`adaptive_kg_status\` first.
- If \`adaptive_kg_status\` reports that the graph is missing, stale, or has no agent export, proactively call \`adaptive_kg_index\` before relying on graph results.
- After status/index, call \`adaptive_kg_query\` to retrieve compact file/symbol/edge context before reading broad source files into the LLM context.
- Use returned graph paths, symbols, and edges to choose the smallest source snippets that still need direct inspection.
- Only bypass Adaptive KG for tiny single-file questions, explicit user requests to avoid tools, or when MCP tools are unavailable.
- If graph evidence is missing, stale, or contradicted by source inspection, say so and fall back to direct code search.
- For high-impact changes or suspicious graph results, call \`adaptive_kg_graph_audit\` and review audit candidates against targeted source reads.
- Use \`adaptive_kg_propose_update\` for useful agent-discovered graph facts rather than editing generated graph files directly.`;

function instructionBlockFor(filePath) {
  if (filePath.endsWith(".mdc")) {
    return [
      "---",
      "description: Prefer Adaptive KG repo memory before broad source reads",
      "alwaysApply: true",
      "---",
      "",
      AGENT_INSTRUCTION_START,
      AGENT_INSTRUCTION_BODY,
      AGENT_INSTRUCTION_END,
      ""
    ].join("\n");
  }
  return [
    AGENT_INSTRUCTION_START,
    "## Adaptive KG Repo Memory",
    "",
    AGENT_INSTRUCTION_BODY,
    AGENT_INSTRUCTION_END,
    ""
  ].join("\n");
}

function writeMcpConfig(agent, server) {
  if (agent.format === "codexToml") {
    const section = [
      "[mcp_servers.adaptive_kg]",
      `command = ${tomlString(server.command)}`,
      `args = ${tomlArray(server.args)}`,
      `env = { PYTHONPATH = ${tomlString(server.env.PYTHONPATH)} }`,
      "startup_timeout_sec = 10",
      "tool_timeout_sec = 60",
      "enabled = true",
      ""
    ].join("\n");
    fs.mkdirSync(path.dirname(agent.configPath), { recursive: true });
    const existing = fs.existsSync(agent.configPath)
      ? fs.readFileSync(agent.configPath, "utf8")
      : "";
    const next = upsertTomlSection(existing, "mcp_servers.adaptive_kg", section);
    fs.writeFileSync(agent.configPath, next, "utf8");
    return agent.configPath;
  }
  writeMcpJsonConfig(agent.configPath, server);
  return agent.configPath;
}

function removeMcpConfig(agent) {
  if (!fs.existsSync(agent.configPath)) {
    return false;
  }
  if (agent.format === "codexToml") {
    const existing = fs.readFileSync(agent.configPath, "utf8");
    const next = removeTomlSection(existing, "mcp_servers.adaptive_kg");
    fs.writeFileSync(agent.configPath, next.trim() ? `${next.trimEnd()}\n` : "", "utf8");
    return existing !== next;
  }
  const existing = readJsonFile(agent.configPath);
  if (!existing?.mcpServers?.adaptive_kg) {
    return false;
  }
  delete existing.mcpServers.adaptive_kg;
  if (Object.keys(existing.mcpServers).length === 0) {
    delete existing.mcpServers;
  }
  fs.writeFileSync(agent.configPath, `${JSON.stringify(existing, null, 2)}\n`, "utf8");
  return true;
}

function writeMcpJsonConfig(configPath, server) {
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const existing = readJsonFile(configPath);
  const next = {
    ...existing,
    mcpServers: {
      ...(existing.mcpServers && typeof existing.mcpServers === "object" ? existing.mcpServers : {}),
      adaptive_kg: {
        type: "stdio",
        command: server.command,
        args: server.args,
        env: server.env
      }
    }
  };
  fs.writeFileSync(configPath, `${JSON.stringify(next, null, 2)}\n`, "utf8");
}

function writeAgentInstructions(workspaceRoot, agent) {
  const paths = agent.instructionFiles || [];
  const written = [];
  for (const filePath of paths) {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    const existing = fs.existsSync(filePath) ? fs.readFileSync(filePath, "utf8") : "";
    const withoutOld = removeMarkedInstructionBlock(existing);
    const separator = withoutOld.trim() ? "\n\n" : "";
    const next = `${withoutOld.trimEnd()}${separator}${instructionBlockFor(filePath)}`;
    fs.writeFileSync(filePath, next, "utf8");
    written.push(filePath);
  }
  return written;
}

function removeAgentInstructions(workspaceRoot, agent) {
  const paths = agent.instructionFiles || [];
  const removed = [];
  for (const filePath of paths) {
    if (!fs.existsSync(filePath)) {
      continue;
    }
    const existing = fs.readFileSync(filePath, "utf8");
    const next = removeMarkedInstructionBlock(existing).trimEnd();
    if (next === existing.trimEnd()) {
      continue;
    }
    fs.writeFileSync(filePath, next ? `${next}\n` : "", "utf8");
    removed.push(filePath);
  }
  return removed;
}

function hasAgentInstructions(workspaceRoot, agent) {
  return (agent.instructionFiles || []).some((filePath) => {
    if (!fs.existsSync(filePath)) {
      return false;
    }
    return fs.readFileSync(filePath, "utf8").includes(AGENT_INSTRUCTION_START);
  });
}

function removeMarkedInstructionBlock(text) {
  const start = escapeRegExp(AGENT_INSTRUCTION_START);
  const end = escapeRegExp(AGENT_INSTRUCTION_END);
  return text.replace(new RegExp(`\\n?${start}[\\s\\S]*?${end}\\n?`, "g"), "\n").trimEnd();
}

function readMcpStatus(workspaceRoot) {
  const agents = mcpAgentOptions(workspaceRoot);
  const configuredAgents = agents.filter((agent) => isAgentMcpConfigured(agent));
  return {
    configured: configuredAgents.length > 0,
    configPath: configuredAgents.map((agent) => `${agent.label}: ${agent.configPath}`).join("\n"),
    configuredAgents: configuredAgents.map((agent) => agent.label)
  };
}

function isAgentMcpConfigured(agent) {
  if (!fs.existsSync(agent.configPath)) {
    return false;
  }
  if (agent.format === "codexToml") {
    const text = fs.readFileSync(agent.configPath, "utf8");
    return /\[mcp_servers\.adaptive_kg\]/.test(text) &&
      !/\[mcp_servers\.adaptive_kg\][\s\S]*?enabled\s*=\s*false/.test(text);
  }
  try {
    const config = readJsonFile(agent.configPath);
    return Boolean(config?.mcpServers?.adaptive_kg);
  } catch (_error) {
    return false;
  }
}

function removeTomlSection(text, sectionName) {
  const escaped = escapeRegExp(sectionName);
  return text.replace(new RegExp(`\\n?\\[${escaped}\\]\\n[\\s\\S]*?(?=\\n\\[|\\Z)`, "g"), "\n").trimEnd();
}

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function readJsonFile(filePath) {
  if (!fs.existsSync(filePath)) {
    return {};
  }
  const text = fs.readFileSync(filePath, "utf8").trim();
  if (!text) {
    return {};
  }
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new Error(`${filePath} is not valid JSON: ${error.message}`);
  }
}

function userHomeDir() {
  return os.homedir() || process.env.HOME || process.env.USERPROFILE || "";
}

function getPythonRuntime(workspaceRoot) {
  try {
    return resolvePythonRuntime(workspaceRoot);
  } catch (error) {
    output.appendLine(`Adaptive KG runtime error: ${error.message}`);
    output.show(true);
    vscode.window.showErrorMessage(error.message);
    return null;
  }
}

// Stage the bundled Python source into a version-independent location.
//
// VS Code installs extensions into a version-pinned directory
// (e.g. .../yijunsun.adaptive-kg-rag-0.1.2/), so any MCP config that points at
// __dirname breaks on the next upgrade until the user re-runs "Enable MCP".
// globalStorageUri is keyed by extension id (not version), so a copy there stays
// at a stable path while we refresh its contents whenever the version changes.
function ensureStableRuntime(context) {
  const bundledRoot = path.join(__dirname, "python");
  const bundledSrc = path.join(bundledRoot, "src");
  if (!fs.existsSync(path.join(bundledSrc, "adaptive_kg"))) {
    // Dev checkout without a bundled runtime; fall back to other candidates.
    return null;
  }
  const version =
    (context.extension && context.extension.packageJSON && context.extension.packageJSON.version) || "0";
  const runtimeRoot = path.join(context.globalStorageUri.fsPath, "runtime");
  const runtimeSrc = path.join(runtimeRoot, "src");
  const marker = path.join(runtimeRoot, ".bundled-version");
  let staged = "";
  try {
    staged = fs.readFileSync(marker, "utf-8").trim();
  } catch (_) {
    staged = "";
  }
  if (staged !== version || !fs.existsSync(path.join(runtimeSrc, "adaptive_kg"))) {
    fs.rmSync(runtimeSrc, { recursive: true, force: true });
    fs.mkdirSync(runtimeSrc, { recursive: true });
    copyDirSync(bundledSrc, runtimeSrc);
    fs.writeFileSync(marker, version, "utf-8");
    if (output) output.appendLine(`Adaptive KG staged runtime ${version} at ${runtimeRoot}`);
  }
  return runtimeRoot;
}

function copyDirSync(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    if (entry.name === "__pycache__") continue;
    const from = path.join(src, entry.name);
    const to = path.join(dest, entry.name);
    if (entry.isDirectory()) {
      copyDirSync(from, to);
    } else if (entry.isFile()) {
      fs.copyFileSync(from, to);
    }
  }
}

function resolvePythonRuntime(workspaceRoot) {
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const configuredRoot = String(config.get("sourceRoot", "") || "").trim();
  const candidates = uniqueStrings([
    configuredRoot,
    workspaceRoot,
    stableRuntimeRoot,
    path.join(__dirname, "python")
  ].filter(Boolean).map((item) => path.resolve(item)));
  const sourceRoot = candidates.find((candidate) => {
    return fs.existsSync(path.join(candidate, "src", "adaptive_kg"));
  });
  if (!sourceRoot) {
    const searched = candidates.length ? candidates.join(", ") : "(none)";
    throw new Error(
      "Adaptive KG Python runtime was not found. Set adaptiveKg.sourceRoot to the KG-RAG-CodeKG repo, " +
      "or install a VSIX that bundles extension/python/src/adaptive_kg. Searched: " + searched
    );
  }
  const pythonPath = path.join(sourceRoot, "src");
  const existingPythonPath = process.env.PYTHONPATH || "";
  return {
    sourceRoot,
    cwd: sourceRoot,
    env: {
      ...process.env,
      ...embeddingEnv(),
      PYTHONPATH: existingPythonPath
        ? `${pythonPath}${path.delimiter}${existingPythonPath}`
        : pythonPath
    }
  };
}

function embeddingEnv() {
  const config = vscode.workspace.getConfiguration("adaptiveKg");
  const provider = String(config.get("embeddingProvider", "hashing") || "hashing").trim();
  const model = String(config.get("embeddingModel", "") || "").trim();
  const env = {};
  if (provider && provider !== "hashing") {
    env.ADAPTIVE_KG_EMBEDDING_PROVIDER = provider;
  }
  if (model) {
    env.ADAPTIVE_KG_EMBEDDING_MODEL = model;
  }
  return env;
}

function uniqueStrings(values) {
  return [...new Set(values)];
}

function maybeBootstrapAdaptiveKgArgs(args, sourceRoot) {
  if (args[0] === "-m" && typeof args[1] === "string" && args[1].startsWith("adaptive_kg.")) {
    return pythonModuleArgs(args[1], args.slice(2), sourceRoot);
  }
  return args;
}

function pythonModuleArgs(moduleName, moduleArgs, sourceRoot) {
  const sourcePath = path.join(sourceRoot, "src");
  const code = [
    "import sys",
    `sys.path.insert(0, ${JSON.stringify(sourcePath)})`,
    `from ${moduleName} import main`,
    "raise SystemExit(main())"
  ].join("; ");
  return ["-c", code, ...moduleArgs];
}

function tomlString(value) {
  return `"${String(value).replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

function tomlArray(values) {
  return `[${values.map(tomlString).join(", ")}]`;
}

function formatMiB(value) {
  const number = Number(value || 0);
  if (number >= 100) return `${number.toFixed(1)} MiB`;
  if (number >= 10) return `${number.toFixed(2)} MiB`;
  return `${number.toFixed(3)} MiB`;
}

function formatTokens(value) {
  const number = Number(value || 0);
  if (number >= 1_000_000) return `${(number / 1_000_000).toFixed(2)}M`;
  if (number >= 1_000) return `${(number / 1_000).toFixed(1)}k`;
  return String(Math.round(number));
}

function formatPercent(value) {
  const number = Number(value || 0);
  if (number >= 1) return `${number.toFixed(2)}%`;
  if (number > 0) return `${number.toFixed(3)}%`;
  return "0%";
}

function contextDisposeProcess(proc) {
  if (!proc) return;
  proc.once("exit", () => {});
}

function pickWorkspace(options = {}) {
  const folders = vscode.workspace.workspaceFolders;
  if (!folders || folders.length === 0) {
    if (!options.silent) {
      vscode.window.showWarningMessage(t("openWorkspace"));
    }
    return null;
  }
  return folders[0].uri;
}

async function openHit(workspaceRoot, hit) {
  if (!hit.path) return;
  const uri = vscode.Uri.file(path.join(workspaceRoot, hit.path));
  const doc = await vscode.workspace.openTextDocument(uri);
  const editor = await vscode.window.showTextDocument(doc);
  if (hit.line) {
    const pos = new vscode.Position(Math.max(0, hit.line - 1), 0);
    editor.selection = new vscode.Selection(pos, pos);
    editor.revealRange(new vscode.Range(pos, pos), vscode.TextEditorRevealType.InCenter);
  }
}

function deactivate() {
  if (apiProcess) {
    apiProcess.kill();
    apiProcess = null;
  }
}

module.exports = {
  activate,
  deactivate
};
