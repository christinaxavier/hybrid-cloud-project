(() => {
  const $ = (sel) => document.querySelector(sel);
  const state = { env: "private", provider: "virtualbox", runtime: "docker", config: null, rules: [], editingId: null, poll: null, fwPoll: null };

  // ---------- helpers ----------
  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    if (res.status === 204) return null;
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Something went wrong.");
    return data;
  }

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([k, v]) => {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    });
    children.flat().forEach((c) => c && node.append(c));
    return node;
  }

  let toastTimer;
  function toast(msg) {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 2800);
  }

  function ago(epoch) {
    const s = Math.max(0, Math.round(Date.now() / 1000 - epoch));
    if (s < 10) return "just now";
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    return `${Math.round(s / 3600)} h ago`;
  }

  // ---------- deployment selector ----------
  function renderEnv() {
    document.body.dataset.env = state.env;
    document.querySelectorAll(".env").forEach((b) =>
      b.setAttribute("aria-checked", String(b.dataset.env === state.env))
    );
    const options = state.config.providers[state.env];
    if (!options.some((o) => o.id === state.provider)) state.provider = options[0].id;

    const box = $("#providers");
    box.replaceChildren(
      ...options.map((o) =>
        el("button", {
          class: "seg", role: "radio", type: "button",
          "aria-checked": String(o.id === state.provider),
          text: o.label,
          onclick: () => { state.provider = o.id; renderEnv(); },
        })
      )
    );
    const current = options.find((o) => o.id === state.provider);
    $("#provider-note").textContent = current.note;
    $("#provider-warning").textContent = current.warning || "";
    $("#provider-warning").hidden = !current.warning;

    $("#runtime-block").hidden = state.env !== "private";
    $("#runtimes").replaceChildren(
      ...state.config.runtimes.map((o) =>
        el("button", {
          class: "seg", role: "radio", type: "button",
          "aria-checked": String(o.id === state.runtime),
          text: o.label,
          onclick: () => { state.runtime = o.id; renderEnv(); },
        })
      )
    );
    const server = current.id !== "lambda";
    $("#apply-rules").disabled = !server;
    $("#apply-rules").textContent = server ? `Apply to ${current.label}` : "Lambda has no firewall";
    const envName = state.env === "private" ? "private cloud" : "public cloud";
    $("#deploy-summary").textContent = `Your application will be built, tested and deployed to the ${envName} using ${current.label}.`;
  }

  async function deploy() {
    const btn = $("#deploy-btn");
    btn.disabled = true;
    try {
      await api("/api/deploy", { method: "POST", body: { target: state.env, provider: state.provider, runtime: state.runtime } });
      await loadDeployments();
      startPolling();
      toast("Deployment started");
    } catch (e) {
      toast(e.message);
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- pipeline ----------
  const STATUS_LABEL = { queued: "Queued", running: "In progress", success: "Deployed", failed: "Failed" };
  const isActive = (d) => d.status === "running" || d.status === "queued";

  function describe(d) {
    const parts = [d.label, d.target === "private" ? "private cloud" : "public cloud"];
    if (d.runtime === "k3s") parts.push("K3s");
    if (d.simulated) parts.push("simulated");
    return parts.join(" · ");
  }

  function renderDeployments(list) {
    const stepper = $("#stepper");
    const status = $("#pipe-status");
    const latest = list[0];

    if (!latest) {
      stepper.replaceChildren(...state.config.stages.map((s) => el("li", { class: "step", text: s })));
      $("#pipe-sub").textContent = "No deployments yet.";
      status.hidden = true;
      $("#pipe-message").hidden = $("#pipe-links").hidden = true;
      $("#history-wrap").hidden = true;
      return;
    }
    stepper.replaceChildren(...latest.stages.map((s) => el("li", { class: `step ${s.state}`, text: s.label })));
    $("#pipe-sub").textContent = describe(latest);
    $("#pipe-message").textContent = latest.message;
    $("#pipe-message").hidden = !latest.message;
    const links = [
      latest.url && latest.status === "success" && el("a", { href: latest.url, target: "_blank", rel: "noopener", text: "Open application" }),
      latest.log && el("a", { href: latest.log, target: "_blank", rel: "noopener", text: "View Jenkins log" }),
    ].filter(Boolean);
    $("#pipe-links").replaceChildren(...links);
    $("#pipe-links").hidden = !links.length;
    status.hidden = false;
    status.className = `status ${latest.status}`;
    status.textContent = STATUS_LABEL[latest.status];

    $("#history-wrap").hidden = list.length < 2;
    $("#history").replaceChildren(
      ...list.slice(1, 6).map((d) =>
        el("li", {},
          el("span", { class: `dot ${d.status}` }),
          el("span", { text: `${describe(d)} · ${STATUS_LABEL[d.status].toLowerCase()}` }),
          el("span", { class: "when", text: ago(d.started) })
        )
      )
    );
  }

  async function loadDeployments() {
    const { deployments } = await api("/api/deployments");
    renderDeployments(deployments);
    return deployments;
  }

  function startPolling() {
    clearTimeout(state.poll);
    // Wait for each answer before asking again; Jenkins can be slow.
    const tick = async () => {
      const list = await loadDeployments().catch(() => null);
      if (!list || list.some(isActive)) {
        state.poll = setTimeout(tick, state.config.simulated ? 600 : 2500);
      }
    };
    state.poll = setTimeout(tick, 600);
  }

  // ---------- firewall ----------
  const SCOPE_LABEL = { private: "Private", public: "Public", both: "Private & public" };

  function renderRules({ rules, ufw }) {
    state.rules = rules;
    const body = $("#rules-body");
    if (!rules.length) {
      body.replaceChildren(el("tr", {}, el("td", { colspan: "6", class: "empty", text: "No rules yet. Add one to allow traffic." })));
    } else {
      body.replaceChildren(
        ...rules.map((r) => {
          const worldSsh = r.port === 22 && r.action === "allow" && /^(0\.0\.0\.0\/0|::\/0)$/.test(r.source);
          return el("tr", {},
            el("td", {}, el("div", { class: "rule-name", text: r.name }), el("div", { class: "rule-meta", text: `${r.protocol.toUpperCase()}` })),
            el("td", { class: "mono", text: String(r.port) }),
            el("td", {}, el("span", { class: "mono", text: r.source }), worldSsh ? el("span", { class: "tag warn", text: "Open to all" }) : null),
            el("td", {}, el("span", { class: `tag ${r.scope}`, text: SCOPE_LABEL[r.scope] })),
            el("td", {}, el("span", { class: `tag ${r.action}`, text: r.action === "allow" ? "Allow" : "Deny" })),
            el("td", { class: "end" },
              el("button", { class: "icon-btn", type: "button", text: "Edit", onclick: () => openDialog(r) }),
              el("button", { class: "icon-btn danger", type: "button", text: "Delete", onclick: () => removeRule(r) })
            )
          );
        })
      );
    }
    $("#ufw-preview").textContent = ufw.length ? ufw.join("\n") : "# No rules apply to the private server.";
  }

  async function loadRules() {
    renderRules(await api("/api/rules"));
  }

  function renderFirewall(last) {
    if (!last) return;
    const text = { queued: "Waiting for Jenkins", running: "Applying", success: "Applied", failed: "Failed to apply" }[last.status];
    $("#fw-status").textContent = `${text} on ${last.label}, ${ago(last.started)}.${last.message ? " " + last.message : ""}`;
    $("#fw-status").classList.toggle("bad", last.status === "failed");
  }

  async function watchFirewall() {
    clearTimeout(state.fwPoll);
    const res = await api("/api/firewall/status").catch(() => null);
    if (res) renderFirewall(res.last);
    if (!res || (res.last && isActive(res.last))) state.fwPoll = setTimeout(watchFirewall, 2500);
  }

  async function applyRules() {
    try {
      renderFirewall(await api("/api/firewall/apply", { method: "POST", body: { provider: state.provider } }));
      watchFirewall();
    } catch (e) { toast(e.message); }
  }

  async function removeRule(rule) {
    if (!confirm(`Delete "${rule.name}"?`)) return;
    try {
      await api(`/api/rules/${rule.id}`, { method: "DELETE" });
      await loadRules();
      toast("Rule deleted");
    } catch (e) { toast(e.message); }
  }

  // ---------- dialog ----------
  const dialog = $("#rule-dialog");
  const form = $("#rule-form");

  function openDialog(rule = null) {
    state.editingId = rule ? rule.id : null;
    $("#dialog-title").textContent = rule ? "Edit rule" : "Add rule";
    form.reset();
    $("#form-error").hidden = true;
    if (rule) {
      ["name", "port", "protocol", "source", "scope", "action"].forEach((k) => (form.elements[k].value = rule[k]));
    }
    dialog.showModal();
    form.elements.name.focus();
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = Object.fromEntries(new FormData(form).entries());
    const editing = state.editingId;
    try {
      await api(editing ? `/api/rules/${editing}` : "/api/rules", { method: editing ? "PUT" : "POST", body });
      dialog.close();
      await loadRules();
      toast(editing ? "Rule updated" : "Rule added");
    } catch (e) {
      const box = $("#form-error");
      box.textContent = e.message;
      box.hidden = false;
    }
  });

  $("#cancel-rule").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  $("#add-rule").addEventListener("click", () => openDialog());
  $("#use-my-ip").addEventListener("click", async () => {
    try {
      const { ip } = await api("/api/myip");
      form.elements.source.value = ip + (ip.includes(":") ? "/128" : "/32");
    } catch (e) { toast(e.message); }
  });

  // ---------- init ----------
  document.querySelectorAll(".env").forEach((b) =>
    b.addEventListener("click", () => { state.env = b.dataset.env; renderEnv(); })
  );
  $("#deploy-btn").addEventListener("click", deploy);
  $("#apply-rules").addEventListener("click", applyRules);

  (async function init() {
    state.config = await api("/api/config");
    $("#mode-chip").textContent = state.config.simulated ? "Simulated · Jenkins not connected" : "Connected to Jenkins";
    $("#mode-chip").hidden = false;
    renderEnv();
    watchFirewall();
    await Promise.all([loadRules(), loadDeployments().then((l) => l.some(isActive) && startPolling())]);
  })().catch(() => toast("Could not reach the server."));
})();
