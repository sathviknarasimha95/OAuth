const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

let ME = null;

async function api(path, init = {}) {
  const r = await fetch(path, { credentials: "include", ...init });
  if (r.status === 401) {
    location.href = "/login";
    throw new Error("unauthorized");
  }
  if (!r.ok) {
    const text = await r.text();
    throw new Error(`${r.status}: ${text}`);
  }
  if (r.status === 204) return null;
  return r.json();
}

async function bootstrap() {
  try {
    ME = await api("/me");
  } catch {
    return showLogin();
  }
  renderUserbox();
  $("#tabs").hidden = false;
  applyScopeGates();
  $$("#tabs a").forEach(a => a.addEventListener("click", () => setTimeout(route, 0)));
  window.addEventListener("hashchange", route);
  route();
}

function showLogin() {
  $("#content").replaceChildren($("#login-template").content.cloneNode(true));
}

function renderUserbox() {
  $("#userbox").innerHTML = `Signed in as <b>${ME.login}</b> · ${ME.roles.join(", ")}
                              <a href="#" id="logout">Log out</a>`;
  $("#logout").onclick = async (e) => {
    e.preventDefault();
    await fetch("/logout", { method: "POST", credentials: "include" });
    location.reload();
  };
}

function applyScopeGates() {
  $$("[data-requires-scope]").forEach(el => {
    const needed = el.dataset.requiresScope;
    if (!ME.scopes.includes(needed)) el.hidden = true;
  });
}

function route() {
  const tab = (location.hash || "#repos").slice(1);
  $$("#tabs a").forEach(a => a.classList.toggle("active", a.dataset.tab === tab));
  if (tab === "repos") return renderRepos();
  if (tab === "builds") return renderBuilds();
  if (tab === "access") return renderAccess();
  renderRepos();
}

async function renderRepos() {
  const tpl = $("#repos-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  applyScopeGates();
  const repos = await api("/api/repos/repos");
  const tbody = $("#repos-table tbody");
  tbody.innerHTML = "";
  for (const r of repos) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${r.full_name}</td><td>${r.private ? "private" : "public"}</td>
                    <td>${r.default_branch}</td><td>${r.archived}</td>
                    <td>${!r.archived && ME.scopes.includes("repo:write")
                        ? `<button data-archive="${r.id}">Archive</button>` : ""}</td>`;
    tbody.appendChild(tr);
  }
  $$("[data-archive]").forEach(b => b.onclick = async () => {
    await api(`/api/repos/repos/${b.dataset.archive}/archive`, { method: "POST" });
    renderRepos();
  });
  $("#new-repo")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api("/api/repos/repos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: fd.get("name"), private: fd.get("private") === "on" }),
    });
    renderRepos();
  });
}

async function renderBuilds() {
  const tpl = $("#builds-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  $("#load-builds").onclick = async () => {
    const id = $("#build-repo-id").value;
    if (!id) return;
    const [workflows, runs] = await Promise.all([
      api(`/api/builds/repos/${id}/workflows`),
      api(`/api/builds/repos/${id}/runs`),
    ]);
    $("#workflows").innerHTML = workflows.map(w => `<li>${w.name} (${w.state})</li>`).join("");
    const tbody = $("#runs-table tbody");
    tbody.innerHTML = "";
    for (const r of runs) {
      const tr = document.createElement("tr");
      const canWrite = ME.scopes.includes("build:write");
      tr.innerHTML = `<td>${r.id}</td><td>${r.name}</td><td>${r.status}</td>
                      <td>${r.conclusion ?? ""}</td><td>${r.actor_login}</td>
                      <td>${canWrite ? `
                        <button data-rerun="${r.id}">Rerun</button>
                        <button data-cancel="${r.id}">Cancel</button>` : ""}</td>`;
      tbody.appendChild(tr);
    }
    $$("[data-rerun]").forEach(b => b.onclick = () =>
      api(`/api/builds/repos/${id}/runs/${b.dataset.rerun}/rerun`, { method: "POST" }).then(() => alert("rerun queued")));
    $$("[data-cancel]").forEach(b => b.onclick = () =>
      api(`/api/builds/repos/${id}/runs/${b.dataset.cancel}/cancel`, { method: "POST" }).then(() => alert("cancel requested")));
  };
}

async function renderAccess() {
  const tpl = $("#access-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  applyScopeGates();
  const [members, teams] = await Promise.all([
    api("/api/access/org/members"),
    api("/api/access/org/teams"),
  ]);
  $("#members").innerHTML = members.map(m => `<li>${m.login} (${m.type})</li>`).join("");
  $("#teams").innerHTML = teams.map(t => `<li>${t.name} — slug: ${t.slug} — id: ${t.id}</li>`).join("");
  $("#add-member")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api(`/api/access/teams/${fd.get("team_id")}/members/${fd.get("username")}`, { method: "PUT" });
    alert("added");
  });
}

bootstrap();
