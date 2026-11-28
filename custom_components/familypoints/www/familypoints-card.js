// Lovelace-kaart voor FamilyPoints in Home Assistant. Laatst gewijzigd: 2026-11-28.
class FamilyPointsCard extends HTMLElement {
  static get observedAttributes() {
    return [];
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._tab = "taken";
    this._adminTab = "wachtrij";
    this._period = "week";
    this._eventData = null;
    this._todoItems = null;
    this._todoLoading = false;
    this._picnicChoice = null;
    this._subscriptions = [];
    this._busy = new Set();
    this._toast = "";
    this._toastTimer = null;
    this._lastDataSignature = "";
    this._dirty = false;
    this._bound = false;
    this._templateDraft = null;
    this._editingTemplate = false;
    this._templateChanged = false;
    this._templateSaving = false;
    this._templateRevision = 0;
  }

  setConfig(config = {}) {
    if (config.picnic_entity && !/^todo\.[a-z0-9_]+$/.test(config.picnic_entity)) {
      throw new Error("picnic_entity moet een geldige todo-entiteit zijn.");
    }
    this._config = { title: "FamilyPoints", ...config };
    if (this._hass) this._renderSafely();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._syncData()) this._renderSafely();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    this._renderSafely();
    this._subscribe();
  }

  disconnectedCallback() {
    for (const unsubscribe of this._subscriptions) {
      try {
        if (typeof unsubscribe === "function") unsubscribe();
        else if (unsubscribe && typeof unsubscribe.then === "function") {
          unsubscribe.then((off) => typeof off === "function" && off());
        }
      } catch (_error) {
        // The Home Assistant connection may already have gone away.
      }
    }
    this._subscriptions = [];
  }

  getCardSize() {
    return 7;
  }

  _subscribe() {
    if (!this._hass?.user?.is_admin) return;
    const connection = this._hass?.connection;
    if (!connection || this._subscriptions.length) return;
    try {
      const subscription = connection.subscribeEvents(
        (event) => {
          if (event?.data) this._eventData = event.data.data ?? event.data;
          this._lastDataSignature = "";
          this._syncData();
          this._renderSafely();
        },
        "familypoints_updated",
      );
      this._subscriptions.push(subscription);
    } catch (_error) {
      // State updates still refresh the card on installations without this event.
    }
  }

  _renderSafely() {
    if (!this._hass) return;
    if (!this._bound) this._bind();
    if (this._editingTemplate) {
      this._dirty = true;
      return;
    }
    const active = this.shadowRoot.activeElement;
    if (
      active &&
      active.matches("input, textarea, select, button") &&
      !active.matches('[data-action="switch-tab"],[data-action="switch-admin-tab"]')
    ) {
      this._dirty = true;
      return;
    }
    this._render();
  }

  _syncData() {
    this._data = this._readData();
    const signature = JSON.stringify({
      user: this._hass?.user?.id,
      admin: this._hass?.user?.is_admin,
      members: this._data.members,
      tasks: this._data.task_instances,
      rewards: this._data.rewards,
      claims: this._data.reward_claims,
      templates: this._data.task_templates,
      ledger: this._data.ledger,
      todo:
        this._hass?.states?.["todo.familypoints_boodschappen"]?.last_updated,
    });
    if (signature !== this._lastDataSignature) {
      this._lastDataSignature = signature;
      if (this._todoItems === null) this._refreshTodo();
      return true;
    }
    return false;
  }

  _readData() {
    const aliases = {
      members: ["members", "gezinsleden", "leden"],
      task_templates: ["task_templates", "templates", "taaksjablonen", "tasks_templates"],
      task_instances: ["task_instances", "instances"],
      rewards: ["rewards", "beloningen"],
      reward_claims: ["reward_claims", "claims", "inwisselingen"],
      ledger: ["ledger", "logboek"],
    };
    const out = Object.fromEntries(Object.keys(aliases).map((key) => [key, null]));
    const candidates = [
      this._eventData,
      this._hass?.familypoints,
      this._hass?.familypoints?.data,
      this._hass?.coordinators?.familypoints?.data,
    ];

    const states = Object.values(this._hass?.states || {});
    for (const state of states) {
      if (!state?.entity_id?.startsWith("sensor.familypoints_")) continue;
      const attrs = state.attributes || {};
      candidates.push(
        attrs.data,
        attrs.coordinator_data,
        attrs.familypoints,
        attrs.familypoints_data,
        attrs,
      );
    }

    for (const candidate of candidates) this._mergeAliases(out, aliases, candidate);

    const members = new Map();
    for (const member of this._asList(out.members)) {
      const id = member?.ha_user_id || member?.user_id;
      if (id) members.set(id, this._normaliseMember(member));
    }
    for (const state of states) {
      const attrs = state.attributes || {};
      if (
        state.entity_id?.startsWith("sensor.familypoints_") &&
        (attrs.ha_user_id || attrs.user_id)
      ) {
        const id = attrs.ha_user_id || attrs.user_id;
        members.set(
          id,
          this._normaliseMember({
            ...members.get(id),
            ...attrs,
            punten_saldo: Number.isFinite(Number(state.state))
              ? Number(state.state)
              : attrs.punten_saldo,
          }),
        );
      }
    }

    out.members = [...members.values()];
    for (const key of Object.keys(out)) out[key] = this._asList(out[key]);
    return out;
  }

  _mergeAliases(out, aliases, candidate) {
    if (!candidate || typeof candidate !== "object") return;
    for (const [key, names] of Object.entries(aliases)) {
      for (const name of names) {
        if (candidate[name] != null) {
          out[key] = this._mergeCollections(out[key], candidate[name]);
          break;
        }
      }
    }
    if (candidate.coordinator && typeof candidate.coordinator === "object") {
      this._mergeAliases(out, aliases, candidate.coordinator);
      this._mergeAliases(out, aliases, candidate.coordinator.data);
    }
  }

  _mergeCollections(existing, incoming) {
    if (existing == null) return incoming;
    if (
      (Array.isArray(existing) || typeof existing === "object") &&
      (Array.isArray(incoming) || typeof incoming === "object")
    ) {
      return { ...this._toObject(existing), ...this._toObject(incoming) };
    }
    return incoming;
  }

  _toObject(value) {
    if (Array.isArray(value)) {
      return Object.fromEntries(
        value.map((item, index) => [
          item?.ha_user_id ||
            item?.user_id ||
            item?.instance_id ||
            item?.template_id ||
            item?.reward_id ||
            item?.claim_id ||
            item?.id ||
            index,
          item,
        ]),
      );
    }
    return value && typeof value === "object" ? value : {};
  }

  _normaliseMember(member = {}) {
    return {
      ...member,
      ha_user_id: member.ha_user_id || member.user_id,
      weergavenaam:
        member.weergavenaam ||
        member.display_name ||
        member.name ||
        "Gezinslid",
      rol: member.rol || member.role || "",
      accentkleur: member.accentkleur || member.accent_color || "#3b82f6",
      punten_saldo: this._number(member.punten_saldo ?? member.balance, 0),
      score_week: this._number(member.score_week, 0),
      score_maand: this._number(member.score_maand, 0),
      score_jaar: this._number(member.score_jaar, 0),
    };
  }

  _asList(value) {
    if (!value) return [];
    if (Array.isArray(value)) return value.filter(Boolean);
    if (typeof value === "object") {
      return Object.entries(value)
        .map(([key, item]) =>
          item && typeof item === "object"
            ? {
                ...item,
                id:
                  item.id ||
                  item.instance_id ||
                  item.template_id ||
                  item.reward_id ||
                  item.claim_id ||
                  key,
              }
            : item,
        )
        .filter(Boolean);
    }
    return [];
  }

  _currentMember() {
    const id = this._hass?.user?.id;
    return (this._data?.members || []).find((member) => member.ha_user_id === id);
  }

  _isParent() {
    return this._currentMember()?.rol === "ouder";
  }

  _taskId(task) {
    return task.instance_id || task.id || "";
  }

  _rewardId(reward) {
    return reward.reward_id || reward.id || "";
  }

  _claimId(claim) {
    return claim.claim_id || claim.id || "";
  }

  _templateId(template) {
    return template.template_id || template.id || "";
  }

  _memberName(userId) {
    return (
      (this._data?.members || []).find((member) => member.ha_user_id === userId)
        ?.weergavenaam || "Onbekend gezinslid"
    );
  }

  _activeTasks() {
    const userId = this._hass?.user?.id;
    return (this._data?.task_instances || []).filter((task) => {
      const status = task.status || "";
      const ids = this._asList(task.toegewezen_user_ids);
      const visible =
        task.toegewezen_aan_user_id === userId ||
        ids.includes(userId) ||
        ids.length === 0 ||
        task.toegewezen_user_ids?.includes?.("all");
      return visible && ["open", "wacht_op_goedkeuring"].includes(status);
    });
  }

  _pendingTasks() {
    return (this._data?.task_instances || []).filter(
      (task) => task.status === "wacht_op_goedkeuring",
    );
  }

  _completedToday() {
    const format = new Intl.DateTimeFormat("en-CA", {
      timeZone: this._hass?.config?.time_zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    });
    const today = format.format(new Date());
    return (this._data?.task_instances || [])
      .filter((task) => {
        const completed = new Date(task.afgemeld_op || task.beoordeeld_op || "");
        return task.status === "goedgekeurd" && !Number.isNaN(completed.getTime()) &&
          format.format(completed) === today;
      })
      .sort((a, b) => new Date(b.afgemeld_op || b.beoordeeld_op) - new Date(a.afgemeld_op || a.beoordeeld_op));
  }

  _openTasksToday() {
    const today = new Date();
    const start = new Date(
      today.getFullYear(),
      today.getMonth(),
      today.getDate(),
    ).getTime();
    const end = start + 24 * 60 * 60 * 1000;
    return (this._data?.task_instances || []).filter((task) => {
      const created = new Date(task.aangemaakt_op || task.created_at || 0).getTime();
      return (
        task.status === "open" &&
        Number.isFinite(created) &&
        created >= start &&
        created < end
      );
    });
  }

  _pendingClaims() {
    return (this._data?.reward_claims || []).filter(
      (claim) => claim.status === "aangevraagd",
    );
  }

  _render() {
    const member = this._currentMember();
    const parent = this._isParent();
    if (this._tab === "beheer" && !parent) this._tab = "taken";
    if (!parent && this._tab === "beheer") this._tab = "taken";
    const tabs = [
      ["taken", "mdi:check-circle-outline", "Taken"],
      ["ranglijst", "mdi:trophy-outline", "Ranglijst"],
      ["beloningen", "mdi:gift-outline", "Beloningen"],
      ["boodschappen", "mdi:cart-outline", "Boodschappen"],
      ...(parent ? [["beheer", "mdi:cog-outline", "Beheer"]] : []),
    ];
    const renderers = {
      taken: () => this._renderTasks(member),
      ranglijst: () => this._renderLeaderboard(),
      beloningen: () => this._renderRewards(member),
      boodschappen: () => this._renderTodo(),
      beheer: () => this._renderAdmin(),
    };
    this.shadowRoot.innerHTML = `
      <style>${this._styles()}</style>
      <ha-card aria-label="${this._attr(this._config?.title || "FamilyPoints")}">
        <main class="content">
          ${member ? renderers[this._tab]() : this._renderMissingProfile()}
        </main>
        <nav class="tabbar" aria-label="FamilyPoints onderdelen">
          ${tabs
            .map(
              ([id, icon, label]) => `
                <button class="tab ${id === this._tab ? "active" : ""}"
                        data-action="switch-tab" data-tab="${id}"
                        aria-current="${id === this._tab ? "page" : "false"}">
                  <ha-icon icon="${icon}"></ha-icon>
                  <span>${label}</span>
                  ${id === "beheer" && this._pendingTasks().length ? `<b class="badge">${this._pendingTasks().length}</b>` : ""}
                </button>`,
            )
            .join("")}
        </nav>
        <div class="toast ${this._toast ? "show" : ""}" role="status" aria-live="polite">${this._escape(this._toast)}</div>
        <div class="confetti" aria-hidden="true"></div>
      </ha-card>`;
    this._restoreTemplateDraft();
    this._dirty = false;
  }

  _renderMissingProfile() {
    return `
      <section class="empty-state">
        <ha-icon icon="mdi:account-question-outline"></ha-icon>
        <h2>FamilyPoints is nog niet beschikbaar</h2>
        <p>Dit Home Assistant-account is niet aan een FamilyPoints-profiel gekoppeld, of de integratie is nog niet klaar met laden.</p>
        <button class="secondary" data-action="refresh">Opnieuw laden</button>
      </section>`;
  }

  _renderTasks(member) {
    const all = this._activeTasks();
    const open = all.filter((task) => task.status === "open");
    const waiting = all.filter((task) => task.status === "wacht_op_goedkeuring");
    const balance = this._number(member.punten_saldo);
    const targetCost = this._number(member.actieve_beloning_kosten);
    const percentage =
      targetCost > 0 ? Math.min(100, Math.round((balance / targetCost) * 100)) : 0;
    const remaining = Math.max(0, targetCost - balance);
    return `
      <section class="profile" style="--member-accent:${this._safeColor(member.accentkleur)}">
        <div class="profile-top">
          <div class="avatar"><ha-icon icon="${this._attr(member.avatar_icoon || "mdi:account")}"></ha-icon></div>
          <div>
            <span class="eyebrow">Jouw puntensaldo</span>
            <h1>${this._escape(member.weergavenaam)}</h1>
          </div>
          <div class="points"><span>⭐</span><strong>${balance}</strong><small>punten</small></div>
        </div>
        ${
          member.actieve_beloning_titel || member.actieve_beloning_id
            ? `
              <div class="goal">
                <div class="goal-copy">
                  <span>🎯 ${this._escape(member.actieve_beloning_titel || "Spaardoel")}</span>
                  <strong>${remaining > 0 ? `Nog ${remaining} punten` : "Doel bereikt!"}</strong>
                </div>
                <div class="progress"><i style="width:${percentage}%"></i></div>
                <small>${balance} / ${targetCost || "?"} punten</small>
              </div>`
            : `<p class="goal-hint">Kies een spaardoel op het tabblad <b>Beloningen</b>.</p>`
        }
      </section>
      <section>
        <div class="section-heading">
          <div><span class="eyebrow">Vandaag</span><h2>Openstaande taken</h2></div>
          <span class="count-pill">${open.length}</span>
        </div>
        <div class="task-list">
          ${open.length ? open.map((task) => this._renderTask(task, member)).join("") : this._empty("mdi:party-popper", "Helemaal klaar!", "Er staan nu geen open taken voor je.")}
        </div>
      </section>
      ${
        waiting.length
          ? `
          <section>
            <div class="section-heading">
              <div><span class="eyebrow">In behandeling</span><h2>Wacht op goedkeuring</h2></div>
              <span class="count-pill amber">${waiting.length}</span>
            </div>
            <div class="task-list">${waiting.map((task) => this._renderWaitingTask(task)).join("")}</div>
          </section>`
          : ""
      }`;
  }

  _renderTask(task, member) {
    const id = this._taskId(task);
    const busy = this._busy.has(`task:${id}`);
    const photoRequired = Boolean(task.foto_verplicht || task.fotoRequired);
    const rejected = Boolean(task.afkeur_reden && task.status === "open");
    return `
      <article class="task-card ${rejected ? "rejected" : ""}">
        <div class="item-icon"><ha-icon icon="${this._attr(task.icoon || "mdi:checkbox-marked-circle-outline")}"></ha-icon></div>
        <div class="item-body">
          <div class="title-row"><h3>${this._escape(task.titel || "Taak")}</h3><span class="points-chip">+${this._number(task.punten)} ptn</span></div>
          ${task.beschrijving ? `<p>${this._escape(task.beschrijving)}</p>` : ""}
          ${rejected ? `<div class="warning-strip"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span><b>Opnieuw doen:</b> ${this._escape(task.afkeur_reden)}</span></div>` : ""}
          ${
            task.toewijzingsmodus === "wie_het_eerst_maalt"
              ? `<p class="shared"><ha-icon icon="mdi:lightning-bolt"></ha-icon> Wie het eerst maalt</p>`
              : ""
          }
          <div class="task-actions">
            <label class="camera-button ${photoRequired ? "required" : ""}" title="${photoRequired ? "Een foto is verplicht" : "Voeg foto toe"}">
              <input type="file" accept="image/*" capture="environment" data-task-photo="${this._attr(id)}">
              <ha-icon icon="mdi:camera-outline"></ha-icon>
              <span>${photoRequired ? "Foto verplicht" : "Foto"}</span>
            </label>
            <button class="success" data-action="complete-task" data-id="${this._attr(id)}" ${busy ? "disabled" : ""}>
              <ha-icon icon="${busy ? "mdi:loading" : "mdi:check"}"></ha-icon>${busy ? "Bezig…" : "Klaar"}
            </button>
          </div>
        </div>
      </article>`;
  }

  _renderWaitingTask(task) {
    return `
      <article class="task-card compact">
        <div class="item-icon waiting"><ha-icon icon="mdi:timer-sand"></ha-icon></div>
        <div class="item-body">
          <div class="title-row"><h3>${this._escape(task.titel || "Taak")}</h3><span class="status waiting">Wachtend</span></div>
          <p>${this._escape(task.afgemeld_op ? this._formatDate(task.afgemeld_op) : "Naar papa of mama gestuurd voor beoordeling.")}</p>
          ${task.foto_url ? `<img class="thumb" src="${this._attr(this._mediaUrl(task.foto_url))}" alt="Bewijsfoto van ${this._attr(task.titel || "taak")}">` : ""}
        </div>
      </article>`;
  }

  _renderLeaderboard() {
    const periodKey = { week: "score_week", maand: "score_maand", jaar: "score_jaar" }[
      this._period
    ];
    const members = [...(this._data?.members || [])]
      .filter((member) => member.actief !== false)
      .sort((a, b) => this._number(b[periodKey]) - this._number(a[periodKey]));
    const max = Math.max(1, ...members.map((member) => this._number(member[periodKey])));
    return `
      <header class="page-header">
        <span class="eyebrow">Gezinsranglijst</span>
        <h1>🏆 Wie staat er bovenaan?</h1>
      </header>
      <div class="segmented" role="group" aria-label="Ranglijstperiode">
        ${[
          ["week", "Deze week"],
          ["maand", "Deze maand"],
          ["jaar", "Dit jaar"],
        ]
          .map(
            ([value, label]) =>
              `<button class="${value === this._period ? "selected" : ""}" data-action="set-period" data-period="${value}">${label}</button>`,
          )
          .join("")}
      </div>
      <section class="podium">
        ${members
          .slice(0, 3)
          .map((member, index) => this._podiumMember(member, index, periodKey))
          .join("")}
      </section>
      ${
        members.length > 3
          ? `<section class="leader-list">${members
              .slice(3)
              .map(
                (member, index) => `
                  <article class="leader-row">
                    <span class="rank">${index + 4}</span>
                    <span class="mini-avatar" style="--member-accent:${this._safeColor(member.accentkleur)}">${this._escape(member.weergavenaam.charAt(0))}</span>
                    <div class="leader-data">
                      <div><b>${this._escape(member.weergavenaam)}</b><strong>${this._number(member[periodKey])} ptn</strong></div>
                      <div class="progress small"><i style="width:${Math.round((this._number(member[periodKey]) / max) * 100)}%"></i></div>
                    </div>
                  </article>`,
              )
              .join("")}</section>`
          : ""
      }
      ${members.length ? "" : this._empty("mdi:trophy-outline", "Nog geen ranglijst", "Er zijn nog geen actieve gezinsleden.")}
    `;
  }

  _podiumMember(member, index, periodKey) {
    const medals = ["🥇", "🥈", "🥉"];
    const labels = ["1e", "2e", "3e"];
    return `
      <article class="podium-person place-${index + 1}" style="--member-accent:${this._safeColor(member.accentkleur)}">
        <span class="medal">${medals[index]}</span>
        <div class="podium-avatar">${this._escape(member.weergavenaam.charAt(0))}</div>
        <h3>${this._escape(member.weergavenaam)}</h3>
        <strong>${this._number(member[periodKey])} ptn</strong>
        <small>${labels[index]} plaats</small>
      </article>`;
  }

  _renderRewards(member) {
    const id = this._hass?.user?.id;
    const rewards = (this._data?.rewards || []).filter((reward) => {
      if (reward.actief === false) return false;
      const visible = reward.zichtbaar_voor_user_ids || ["all"];
      return visible.includes("all") || visible.includes(id);
    });
    const balance = this._number(member?.punten_saldo);
    return `
      <header class="page-header">
        <span class="eyebrow">Waar spaar jij voor?</span>
        <h1>🎁 Beloningen</h1>
        <p>Je hebt <b>${balance} punten</b> om in te wisselen.</p>
      </header>
      <section class="reward-grid">
        ${
          rewards.length
            ? rewards
                .map((reward) => {
                  const rewardId = this._rewardId(reward);
                  const cost = this._number(reward.kosten);
                  const selected =
                    member?.actieve_beloning_id === rewardId ||
                    member?.actieve_beloning_titel === reward.titel;
                  const canClaim = balance >= cost;
                  return `
                    <article class="reward-card ${selected ? "selected-goal" : ""}">
                      ${selected ? `<span class="goal-label">Jouw doel</span>` : ""}
                      <div class="reward-icon"><ha-icon icon="${this._attr(reward.icoon || "mdi:gift")}"></ha-icon></div>
                      <h3>${this._escape(reward.titel || "Beloning")}</h3>
                      <p>${this._escape(reward.beschrijving || "Een leuke beloning voor je punten.")}</p>
                      <strong class="reward-cost">⭐ ${cost} punten</strong>
                      <div class="reward-actions">
                        <button class="secondary" data-action="choose-goal" data-id="${this._attr(rewardId)}" ${selected ? "disabled" : ""}>
                          <ha-icon icon="mdi:star-outline"></ha-icon>${selected ? "Huidig doel" : "Kies als doel"}
                        </button>
                        <button class="success" data-action="claim-reward" data-id="${this._attr(rewardId)}" ${canClaim ? "" : "disabled"}>
                          <ha-icon icon="mdi:gift-open-outline"></ha-icon>${canClaim ? "Inwisselen" : `Nog ${Math.max(0, cost - balance)} nodig`}
                        </button>
                      </div>
                    </article>`;
                })
                .join("")
            : this._empty("mdi:gift-off-outline", "Nog geen beloningen", "Een ouder kan beloningen toevoegen bij Beheer.")
        }
      </section>`;
  }

  _renderTodo() {
    const items = this._todoItems || [];
    const completed = items.filter((item) => item.status === "completed");
    const picnic = this._config?.picnic_entity;
    const picnicState = picnic && this._hass?.states?.[picnic];
    const picnicAvailable = picnicState && !["unknown", "unavailable"].includes(picnicState.state);
    return `
      <header class="page-header">
        <span class="eyebrow">Samen geregeld</span>
        <h1>🛒 Boodschappenlijst</h1>
        <p>Voeg iets toe en vink boodschappen af terwijl je shopt.</p>
        ${this._isParent() && picnic ? `<p>${picnicAvailable ? "Kies en keur een Picnic-product goed voordat het wordt toegevoegd." : "De ingestelde Picnic-winkelwagen is niet beschikbaar."}</p>` : ""}
      </header>
      ${this._isParent() ? this._renderPicnicChoice() : ""}
      <form class="quick-add" data-form="todo">
        <label class="sr-only" for="fp-todo-new">Nieuw item</label>
        <ha-icon icon="mdi:plus"></ha-icon>
        <input id="fp-todo-new" name="summary" autocomplete="off" placeholder="Wat hebben we nodig?" required>
        <button type="submit" class="primary">Toevoegen</button>
      </form>
      ${
        this._todoLoading
          ? `<div class="loading"><ha-icon icon="mdi:loading"></ha-icon> Lijst laden…</div>`
          : items.length
            ? `<section class="todo-list">${items
                .map(
                  (item) => `
                    <article class="todo-item ${item.status === "completed" ? "done" : ""}">
                      <label class="check-row">
                        <input type="checkbox" data-action="toggle-todo" data-id="${this._attr(item.uid)}"
                               ${item.status === "completed" ? "checked" : ""}>
                        <span>${this._escape(item.summary || item.name || "")}</span>
                      </label>
                      ${item.due ? `<small><ha-icon icon="mdi:calendar"></ha-icon>${this._escape(this._formatDate(item.due))}</small>` : ""}
                      ${this._isParent() && picnicAvailable && item.status !== "completed" ? `<button class="secondary picnic-button" data-action="send-to-picnic" data-id="${this._attr(item.uid)}" ${this._picnicChoice ? "disabled" : ""} aria-label="Kies een Picnic-product voor ${this._attr(item.summary || item.name || "boodschap")}">Picnic</button>` : ""}
                      <button class="icon-button" data-action="remove-todo" data-id="${this._attr(item.uid)}" aria-label="Verwijder ${this._attr(item.summary || "item")}">
                        <ha-icon icon="mdi:delete-outline"></ha-icon>
                      </button>
                    </article>`,
                )
                .join("")}</section>`
            : this._empty("mdi:cart-check", "De lijst is leeg", "Voeg hierboven de eerste boodschap toe.")
      }
      <button class="secondary clear-completed" data-action="clear-todos" ${completed.length ? "" : "disabled"}>
        <ha-icon icon="mdi:delete-sweep-outline"></ha-icon>Afgevinkte wissen (${completed.length})
      </button>`;
  }

  _renderPicnicChoice() {
    const choice = this._picnicChoice;
    if (!choice) return "";
    return `
      <section class="picnic-choice" aria-label="Picnic-product kiezen">
        <h2>Picnic: ${this._escape(choice.summary)}</h2>
        ${choice.loading ? "<p>Producten zoeken…</p>" : ""}
        ${choice.message ? `<p role="status">${this._escape(choice.message)}</p>` : ""}
        ${!choice.loading && !choice.message && !choice.products.length ? "<p>Geen producten gevonden. Pas de boodschap aan en probeer opnieuw.</p>" : ""}
        ${choice.products.map((product) => `
          <button type="button" class="picnic-product ${choice.selected === product.id ? "selected" : ""}"
                  data-action="select-picnic-product" data-id="${this._attr(product.id)}"
                  aria-pressed="${choice.selected === product.id}" ${choice.saving || choice.blocked ? "disabled" : ""}>
            <strong>${this._escape(product.name)}</strong>
            <span>${this._escape([product.unit, Number.isInteger(product.price) ? new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR" }).format(product.price / 100) : null].filter(Boolean).join(" · "))}</span>
          </button>`).join("")}
        <div class="picnic-actions">
          <button type="button" class="secondary" data-action="cancel-picnic" ${choice.saving ? "disabled" : ""}>${choice.blocked ? "Sluiten" : "Annuleren"}</button>
          <button type="button" class="primary" data-action="approve-picnic" ${!choice.selected || choice.loading || choice.saving || choice.blocked ? "disabled" : ""}>${choice.saving ? "Toevoegen…" : "Goedkeuren en toevoegen"}</button>
        </div>
      </section>`;
  }

  _renderAdmin() {
    const pendingTasks = this._pendingTasks();
    const pendingClaims = this._pendingClaims();
    const completedToday = this._completedToday();
    const canReactivate = Boolean(this._hass?.services?.familypoints?.taak_opnieuw_activeren);
    if (!canReactivate && this._adminTab === "afgerond") this._adminTab = "wachtrij";
    const tabs = [
      ["wachtrij", "Goedkeuren & uitkeren", "mdi:check-decagram-outline", pendingTasks.length + pendingClaims.length],
      ...(canReactivate ? [["afgerond", "Afgerond vandaag", "mdi:check-all", completedToday.length]] : []),
      ["punten", "Snelle punten", "mdi:star-plus-outline", 0],
      ["inhoud", "Taken & beloningen", "mdi:playlist-edit", 0],
      ["logboek", "Logboek", "mdi:history", 0],
    ];
    const renderers = {
      wachtrij: () => this._renderApprovalQueue(pendingTasks, pendingClaims),
      afgerond: () => this._renderCompletedToday(completedToday),
      punten: () => this._renderQuickPoints(),
      inhoud: () => this._renderContentAdmin(),
      logboek: () => this._renderLedger(),
    };
    return `
      <header class="page-header">
        <span class="eyebrow">Voor ouders</span>
        <h1>⚙️ Beheer</h1>
      </header>
      <nav class="subtabs" aria-label="Beheer onderdelen">
        ${tabs
          .map(
            ([id, label, icon, count]) => `
              <button class="${this._adminTab === id ? "selected" : ""}" data-action="switch-admin-tab" data-tab="${id}">
                <ha-icon icon="${icon}"></ha-icon><span>${label}</span>${count ? `<b>${count}</b>` : ""}
              </button>`,
          )
          .join("")}
      </nav>
      ${renderers[this._adminTab]()}
    `;
  }

  _renderCompletedToday(tasks = this._completedToday()) {
    return `
      <section class="admin-section">
        <div class="section-heading"><h2>Afgerond vandaag</h2><span class="count-pill">${tasks.length}</span></div>
        <p>Goedgekeurde taken van vandaag. Bij opnieuw activeren blijven verdiende punten staan.</p>
        ${tasks.length ? tasks.map((task) => `
          <article class="claim-card completed-task">
            <div class="item-icon"><ha-icon icon="${this._attr(task.icoon || "mdi:checkbox-marked-outline")}"></ha-icon></div>
            <div class="item-body">
              <h3>${this._escape(task.titel || "Taak")}</h3>
              <p>${this._escape(this._memberName(task.uitgevoerd_door_user_id))} · ${this._escape(this._formatDate(task.afgemeld_op || task.beoordeeld_op))} · +${this._number(task.punten)} ptn</p>
            </div>
            <button class="secondary" data-action="reactivate-task" data-id="${this._attr(this._taskId(task))}" ${this._busy.has(`reactivate:${this._taskId(task)}`) ? "disabled" : ""}>
              <ha-icon icon="mdi:refresh"></ha-icon>Opnieuw activeren
            </button>
          </article>`).join("") : this._empty("mdi:check-all", "Nog geen afgeronde taken", "Goedgekeurde taken verschijnen hier zodra ze vandaag zijn afgemeld.")}
      </section>`;
  }

  _renderApprovalQueue(tasks, claims) {
    const openToday = this._openTasksToday();
    return `
      <section class="admin-section">
        <div class="section-heading"><h2>Open taken vandaag</h2><span class="count-pill amber">${openToday.length}</span></div>
        ${
          openToday.length
            ? `<div class="open-task-overview">${openToday
                .map((task) => {
                  const ids = this._asList(task.toegewezen_user_ids);
                  const names = ids.length
                    ? ids.map((id) => this._memberName(id)).join(", ")
                    : "Elk gezinslid";
                  return `
                    <article class="today-task-row">
                      <div class="today-task-icon"><ha-icon icon="${this._attr(task.icoon || "mdi:checkbox-marked-outline")}"></ha-icon></div>
                      <div class="today-task-copy">
                        <b>${this._escape(task.titel || "Taak")}</b>
                        <span>${this._escape(names)}</span>
                      </div>
                      <strong>+${this._number(task.punten)} ptn</strong>
                      ${task.toewijzingsmodus === "wie_het_eerst_maalt" ? `<span class="shared-chip">Gedeeld</span>` : ""}
                    </article>`;
                })
                .join("")}</div>`
            : this._empty("mdi:calendar-check-outline", "Geen open taken vandaag", "Nieuwe taken verschijnen hier zodra ze voor vandaag zijn aangemaakt.")
        }
      </section>
      <section class="admin-section">
        <div class="section-heading"><h2>Te beoordelen taken</h2><span class="count-pill red">${tasks.length}</span></div>
        ${
          tasks.length
            ? tasks.map((task) => this._renderApprovalTask(task)).join("")
            : this._empty("mdi:check-all", "Geen taken in de wachtrij", "Alle ingediende taken zijn verwerkt.")
        }
      </section>
      <section class="admin-section">
        <div class="section-heading"><h2>Beloningen uitkeren</h2><span class="count-pill">${claims.length}</span></div>
        ${
          claims.length
            ? claims
                .map(
                  (claim) => `
                    <article class="claim-card">
                      <div class="item-icon"><ha-icon icon="mdi:gift-outline"></ha-icon></div>
                      <div class="item-body">
                        <h3>${this._escape(claim.reward_titel || "Beloning")}</h3>
                        <p><b>${this._escape(this._memberName(claim.user_id))}</b> wisselde ${this._number(claim.kosten)} punten in op ${this._escape(this._formatDate(claim.aangevraagd_op))}.</p>
                      </div>
                      <button class="primary" data-action="fulfill-reward" data-id="${this._attr(this._claimId(claim))}">
                        <ha-icon icon="mdi:hand-coin-outline"></ha-icon>Uitgekeerd
                      </button>
                    </article>`,
                )
                .join("")
            : `<p class="muted centered">Geen openstaande beloningen om uit te keren.</p>`
        }
      </section>`;
  }

  _renderApprovalTask(task) {
    const id = this._taskId(task);
    const ai = task.ai_oordeel;
    return `
      <article class="approval-card">
        <div class="approval-media">
          ${
            task.foto_url
              ? `<button class="photo-button" data-action="open-photo" data-url="${this._attr(this._mediaUrl(task.foto_url))}" aria-label="Bekijk foto op volledig formaat">
                   <img src="${this._attr(this._mediaUrl(task.foto_url))}" alt="Bewijsfoto">
                   <span><ha-icon icon="mdi:magnify-plus-outline"></ha-icon>Vergroten</span>
                 </button>`
              : `<div class="no-photo"><ha-icon icon="mdi:image-off-outline"></ha-icon><span>Geen foto</span></div>`
          }
        </div>
        <div class="approval-info">
          <div class="title-row">
            <h3>${this._escape(task.titel || "Taak")}</h3>
            <span class="points-chip">+${this._number(task.punten)} ptn</span>
          </div>
          <p><b>${this._escape(this._memberName(task.uitgevoerd_door_user_id || task.aangemaakt_door_user_id))}</b> · ${this._escape(this._formatDate(task.afgemeld_op))}</p>
          ${
            ai
              ? `<div class="ai-judgement ai-${this._attr(ai.status || "onbekend")}">
                   <ha-icon icon="mdi:robot-outline"></ha-icon>
                   <div><b>AI-advies: ${this._escape(this._humanize(ai.status))}</b>
                   ${ai.zekerheid != null ? `<span>${Math.round(this._number(ai.zekerheid) * 100)}% zekerheid</span>` : ""}
                   ${ai.toelichting ? `<p>${this._escape(ai.toelichting)}</p>` : ""}</div>
                 </div>`
              : ""
          }
          <label class="field full">
            <span>Reden bij afwijzen</span>
            <textarea name="reject-reason-${this._attr(id)}" rows="2" placeholder="Wat moet de volgende keer beter?"></textarea>
          </label>
          <div class="action-row">
            <button class="danger" data-action="reject-task" data-id="${this._attr(id)}"><ha-icon icon="mdi:close"></ha-icon>Afwijzen</button>
            <button class="success" data-action="approve-task" data-id="${this._attr(id)}"><ha-icon icon="mdi:check"></ha-icon>Goedkeuren</button>
          </div>
        </div>
      </article>`;
  }

  _renderQuickPoints() {
    const children = (this._data?.members || []).filter(
      (member) => member.rol === "kind" && member.actief !== false,
    );
    return `
      <form class="form-card" data-form="quick-points">
        <div class="form-intro">
          <ha-icon icon="mdi:star-plus-outline"></ha-icon>
          <div><h2>Snelle punten</h2><p>Geef een bonus of trek strafpunten af. De reden komt in het logboek.</p></div>
        </div>
        <label class="field">
          <span>Gezinslid</span>
          <select name="ha_user_id" required>
            <option value="">Kies een kind…</option>
            ${children.map((member) => `<option value="${this._attr(member.ha_user_id)}">${this._escape(member.weergavenaam)} (${this._number(member.punten_saldo)} ptn)</option>`).join("")}
          </select>
        </label>
        <fieldset class="point-picker">
          <legend>Aantal punten</legend>
          ${[5, 10, 20, -5, -10]
            .map(
              (points, index) =>
                `<label class="point-option ${points < 0 ? "minus" : "plus"}"><input type="radio" name="punten" value="${points}" ${index === 0 ? "checked" : ""}><span>${points > 0 ? "+" : ""}${points}</span></label>`,
            )
            .join("")}
        </fieldset>
        <label class="field full">
          <span>Reden</span>
          <input name="reden" maxlength="200" required placeholder="Bijvoorbeeld: Zondag extra goed geholpen">
        </label>
        <button class="primary wide" type="submit"><ha-icon icon="mdi:content-save-outline"></ha-icon>Punten aanpassen</button>
      </form>`;
  }

  _renderContentAdmin() {
    const templates = (this._data?.task_templates || []).filter(
      (template) => template.actief !== false,
    );
    const rewards = (this._data?.rewards || []).filter(
      (reward) => reward.actief !== false,
    );
    const members = (this._data?.members || []).filter(
      (member) => member.actief !== false,
    );
    return `
      <div class="admin-workspace">
        <section class="builder-section">
          <div class="builder-heading">
            <div><span class="eyebrow">Taken</span><h2>${this._editingTemplate ? "Taak instellen" : "Taken beheren"}</h2></div>
            <span class="count-pill">${templates.length}</span>
          </div>
          ${!this._editingTemplate ? `
          <button type="button" class="primary wide" data-action="new-template"><ha-icon icon="mdi:plus"></ha-icon>Nieuwe taak</button>
          <div class="template-list">
          ${
            templates.length
              ? `<div class="manage-list">${templates
                  .map(
                    (template) => `
                      <article class="manage-row">
                        <ha-icon icon="${this._attr(template.icoon || "mdi:checkbox-marked-outline")}"></ha-icon>
                        <div><b>${this._escape(template.titel || "Taak")}</b><small>${this._number(template.punten)} ptn · ${this._escape(this._humanize(template.herhaling?.type || template.toewijzingsmodus || ""))}</small></div>
                        <button class="icon-button" data-action="edit-template" data-id="${this._attr(this._templateId(template))}" aria-label="Taak bewerken"><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
                        <button class="icon-button danger-icon" data-action="delete-template" data-id="${this._attr(this._templateId(template))}" aria-label="Taak verwijderen"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
                      </article>`,
                  )
                  .join("")}</div>`
              : `<div class="builder-empty"><ha-icon icon="mdi:playlist-plus"></ha-icon><span>Er zijn nog geen taken.</span></div>`
          }
          </div>` : `
          <form data-form="template" class="builder-form">
            <input type="hidden" name="template_id">
            <div class="template-fields">
                <label class="plain-field"><span>Titel</span><input name="titel" required maxlength="100" placeholder="Bijvoorbeeld: Vaatwasser uitruimen"></label>
                <label class="plain-field"><span>Punten</span><input name="punten" type="number" min="0" max="10000" value="5" required></label>
                <label class="plain-field"><span>Toewijzing</span>
                  <select name="toewijzingsmodus">
                    <option value="individueel">Individueel — één gezinslid</option>
                    <option value="iedereen">Iedereen — elk geselecteerd gezinslid</option>
                    <option value="wie_het_eerst_maalt">Wie het eerst maalt — alle gezinsleden</option>
                  </select>
                </label>
                <fieldset class="member-picker">
                  <legend>Kies gezinsleden</legend>
                  <small>Bij “Wie het eerst maalt” zijn alle actieve gezinsleden automatisch geselecteerd.</small>
                  <div class="member-picker-grid">
                    ${members.map((member) => `
                      <label>
                        <input type="checkbox" name="toegewezen_user_ids" value="${this._attr(member.ha_user_id)}">
                        <span><ha-icon icon="${member.rol === "ouder" ? "mdi:account-tie" : "mdi:account"}"></ha-icon>${this._escape(member.weergavenaam)}${member.rol === "ouder" ? " · Ouder" : ""}</span>
                      </label>`).join("")}
                  </div>
                </fieldset>
                <label class="plain-field"><span>Herhaling</span>
                  <select name="herhaling_type">
                    <option value="eenmalig">Eenmalig</option><option value="dagelijks">Dagelijks</option><option value="wekelijks">Wekelijks</option><option value="interval">Interval</option>
                  </select>
                </label>
                <details class="template-options">
                  <summary>Meer opties: beschrijving, planning en controle</summary>
                  <label class="plain-field"><span>Beschrijving</span><textarea name="beschrijving" rows="2" placeholder="Wat hoort er bij de taak?"></textarea></label>
                  <label class="plain-field"><span>MDI-icoon</span><input name="icoon" placeholder="mdi:checkbox-marked-outline"></label>
                  <label class="plain-field"><span>Tijd</span><input type="time" name="herhaling_tijd" value="17:00"></label>
                <div class="option-stack">
                  <label><input type="checkbox" name="direct_aanmaken" checked><span><b>Nu aanmaken</b><small>Bij een eenmalige taak direct tonen bij de geselecteerde gezinsleden.</small></span></label>
                  <label><input type="checkbox" name="goedkeuring_vereist" checked><span><b>Goedkeuring vereist</b><small>Een ouder controleert de taak voordat punten worden toegekend.</small></span></label>
                  <label><input type="checkbox" name="foto_verplicht"><span><b>Fotobewijs verplicht</b><small>De deelnemer voegt vanuit de mobiele app een foto toe.</small></span></label>
                  <label><input type="checkbox" name="ai_beoordeling_actief"><span><b>AI-beoordeling</b><small>Gebruik de geconfigureerde AI als advies bij foto’s.</small></span></label>
                </div>
                <label class="plain-field"><span>AI-criteria</span><textarea name="ai_criteria" rows="2" placeholder="Waar moet de AI naar kijken?"></textarea></label>
                <fieldset class="weekday-picker"><legend>Wekelijkse dagen</legend>
                  ${["ma", "di", "wo", "do", "vr", "za", "zo"]
                    .map((day) => {
                      const codes = { ma: "mon", di: "tue", wo: "wed", do: "thu", vr: "fri", za: "sat", zo: "sun" };
                      return `<label><input type="checkbox" name="herhaling_dagen" value="${codes[day]}"><span>${day}</span></label>`;
                    })
                    .join("")}
                </fieldset>
                <div class="two-fields">
                  <label class="plain-field"><span>Interval (dagen)</span><input type="number" name="interval_dagen" min="1" value="3"></label>
                  <label class="plain-field"><span>Als taak verloopt</span><select name="verloop_beleid"><option value="blijft_staan">Blijft staan</option><option value="vervalt_bij_reset">Vervalt bij reset</option></select></label>
                </div>
                </details>
            </div>
            <div class="save-status" role="status" aria-live="polite"><ha-icon icon="mdi:information-outline"></ha-icon><span>Vul de taak in en kies voor wie deze is.</span></div>
            <div class="builder-actions">
              <button type="button" class="secondary" data-action="cancel-template">Terug</button>
              <button type="button" class="primary" data-action="save-template"><ha-icon icon="mdi:content-save-outline"></ha-icon>Taak opslaan</button>
            </div>
          </form>`}
        </section>
        ${!this._editingTemplate ? `<section class="builder-section">
          <div class="builder-heading">
            <div><span class="eyebrow">Beloningen</span><h2>Beloning toevoegen</h2></div>
            <span class="count-pill">${rewards.length}</span>
          </div>
          ${
            rewards.length
              ? `<div class="manage-list">${rewards
                  .map(
                    (reward) => `
                      <article class="manage-row">
                        <ha-icon icon="${this._attr(reward.icoon || "mdi:gift-outline")}"></ha-icon>
                        <div><b>${this._escape(reward.titel || "Beloning")}</b><small>${this._number(reward.kosten)} punten</small></div>
                        <button class="icon-button" data-action="edit-reward" data-id="${this._attr(this._rewardId(reward))}" aria-label="Beloning bewerken"><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
                        <button class="icon-button danger-icon" data-action="delete-reward" data-id="${this._attr(this._rewardId(reward))}" aria-label="Beloning verwijderen"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
                      </article>`,
                  )
                  .join("")}</div>`
              : `<div class="builder-empty"><ha-icon icon="mdi:gift-outline"></ha-icon><span>Nog geen beloningen.</span></div>`
          }
          <form data-form="reward" class="builder-form compact-builder">
            <input type="hidden" name="reward_id">
            <label class="plain-field"><span>Titel</span><input name="titel" required maxlength="100"></label>
            <div class="two-fields">
              <label class="plain-field"><span>Kosten</span><input name="kosten" type="number" min="1" required></label>
              <label class="plain-field"><span>MDI-icoon</span><input name="icoon" placeholder="mdi:gift-outline"></label>
            </div>
            <label class="plain-field"><span>Beschrijving</span><textarea name="beschrijving" rows="3"></textarea></label>
            <label class="plain-field"><span>Zichtbaar voor</span>
              <select name="zichtbaar_voor_user_ids" multiple size="4">
                <option value="all">Alle gezinsleden</option>
                ${members.map((member) => `<option value="${this._attr(member.ha_user_id)}">${this._escape(member.weergavenaam)}</option>`).join("")}
              </select>
              <small>Niets kiezen betekent zichtbaar voor iedereen.</small>
            </label>
            <div class="builder-actions">
              <button type="button" class="secondary" data-action="reset-reward">Nieuwe beloning</button>
              <button type="submit" class="primary"><ha-icon icon="mdi:content-save-outline"></ha-icon>Beloning opslaan</button>
            </div>
          </form>
        </section>` : ""}
      </div>`;
  }

  _renderLedger() {
    const ledger = [...(this._data?.ledger || [])]
      .sort((a, b) => new Date(b.tijdstip || 0) - new Date(a.tijdstip || 0))
      .slice(0, 50);
    return `
      <section class="admin-section">
        <div class="section-heading"><div><span class="eyebrow">Laatste 50 mutaties</span><h2>Puntenlogboek</h2></div></div>
        ${
          ledger.length
            ? `<div class="ledger">${ledger
                .map(
                  (entry) => `
                    <article class="ledger-row">
                      <div class="ledger-icon ${this._number(entry.mutatie) < 0 ? "negative" : ""}">
                        <ha-icon icon="${this._ledgerIcon(entry.type)}"></ha-icon>
                      </div>
                      <div><b>${this._escape(entry.omschrijving || this._humanize(entry.type))}</b>
                        <small>${this._escape(this._memberName(entry.user_id))} · ${this._escape(this._formatDate(entry.tijdstip))}</small></div>
                      <strong class="${this._number(entry.mutatie) < 0 ? "negative-text" : "positive-text"}">${this._number(entry.mutatie) > 0 ? "+" : ""}${this._number(entry.mutatie)}</strong>
                    </article>`,
                )
                .join("")}</div>`
            : this._empty("mdi:history", "Nog geen puntmutaties", "Hier verschijnen taak-, bonus-, straf- en beloningsmutaties.")
        }
      </section>`;
  }

  _bind() {
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
    this.shadowRoot.addEventListener("submit", (event) => this._onSubmit(event));
    this.shadowRoot.addEventListener("change", (event) => this._onChange(event));
    this.shadowRoot.addEventListener("input", (event) => {
      if (event.target.closest('[data-form="template"]')) {
        this._templateChanged = true;
        this._templateRevision += 1;
      }
    });
    this.shadowRoot.addEventListener("focusout", () => {
      if (!this._dirty) return;
      window.setTimeout(() => {
        if (!this.shadowRoot.activeElement) this._renderSafely();
      }, 50);
    });
    this._bound = true;
  }

  async _onClick(event) {
    const control = event.target.closest("[data-action]");
    if (!control || control.disabled) return;
    const action = control.dataset.action;
    const id = control.dataset.id;
    try {
      switch (action) {
        case "switch-tab":
          if (!this._leaveTemplateEditor()) break;
          this._tab = control.dataset.tab;
          this._render();
          break;
        case "switch-admin-tab":
          if (!this._leaveTemplateEditor()) break;
          this._adminTab = control.dataset.tab;
          this._render();
          break;
        case "set-period":
          this._period = control.dataset.period;
          this._render();
          break;
        case "complete-task":
          await this._completeTask(id);
          break;
        case "approve-task":
          await this._service("taak_goedkeuren", { instance_id: id }, "Taak goedgekeurd.");
          break;
        case "reactivate-task":
          if (this._busy.has(`reactivate:${id}`)) break;
          this._busy.add(`reactivate:${id}`);
          control.disabled = true;
          try {
            await this._service("taak_opnieuw_activeren", { instance_id: id }, "Taak opnieuw actief. Verdiende punten blijven staan.");
          } finally {
            this._busy.delete(`reactivate:${id}`);
            control.disabled = false;
          }
          break;
        case "reject-task": {
          const reason =
            this.shadowRoot.querySelector(
              `[name="reject-reason-${this._cssEscape(id)}"]`,
            )?.value?.trim() || "";
          await this._service(
            "taak_afkeuren",
            { instance_id: id, reden: reason },
            "Taak afgewezen en teruggezet.",
          );
          break;
        }
        case "choose-goal":
          await this._service("spaardoel_kiezen", { reward_id: id }, "Spaardoel gekozen!");
          break;
        case "claim-reward":
          await this._service(
            "beloning_inwisselen",
            { reward_id: id },
            "Beloning ingewisseld! 🎉",
            true,
          );
          break;
        case "fulfill-reward":
          await this._service(
            "beloning_uitkeren",
            { claim_id: id },
            "Beloning gemarkeerd als uitgekeerd.",
          );
          break;
        case "remove-todo":
          await this._todoService("remove_item", { item: id });
          break;
        case "send-to-picnic":
          await this._searchPicnic(id);
          break;
        case "select-picnic-product":
          if (this._picnicChoice?.products.some((product) => product.id === id)) {
            this._picnicChoice.selected = id;
            this._render();
          }
          break;
        case "cancel-picnic":
          if (!this._picnicChoice?.saving) {
            this._picnicChoice = null;
            this._render();
          }
          break;
        case "approve-picnic":
          await this._approvePicnic();
          break;
        case "clear-todos":
          await this._clearTodos();
          break;
        case "edit-template":
          this._fillTemplate(id);
          break;
        case "new-template":
          this._templateDraft = null;
          this._templateChanged = false;
          this._editingTemplate = true;
          this._render();
          break;
        case "save-template": {
          const form = control.closest("form");
          if (form) await this._saveTemplate(form);
          break;
        }
        case "delete-template":
          await this._confirmDelete(
            "Dit taaksjabloon verwijderen?",
            "taak_sjabloon_verwijderen",
            { template_id: id },
            "Taaksjabloon verwijderd.",
          );
          break;
        case "cancel-template":
          if (this._leaveTemplateEditor()) this._render();
          break;
        case "edit-reward":
          this._fillReward(id);
          break;
        case "delete-reward":
          await this._confirmDelete(
            "Deze beloning verwijderen?",
            "beloning_verwijderen",
            { reward_id: id },
            "Beloning verwijderd.",
          );
          break;
        case "reset-reward":
          this.shadowRoot.querySelector('[data-form="reward"]')?.reset();
          break;
        case "open-photo":
          window.open(control.dataset.url, "_blank", "noopener,noreferrer");
          break;
        case "refresh":
          this._syncData();
          this._todoItems = null;
          await this._refreshTodo();
          this._render();
          break;
      }
    } catch (error) {
      this._notify(this._errorMessage(error), true);
    }
  }

  async _onSubmit(event) {
    event.preventDefault();
    const form = event.target;
    try {
      switch (form.dataset.form) {
        case "todo": {
          const summary = new FormData(form).get("summary")?.toString().trim();
          if (summary) {
            await this._todoService("add_item", { item: summary });
            form.reset();
          }
          break;
        }
        case "quick-points":
          await this._saveQuickPoints(form);
          break;
        case "template":
          await this._saveTemplate(form);
          break;
        case "reward":
          await this._saveReward(form);
          break;
      }
    } catch (error) {
      this._notify(this._errorMessage(error), true);
    }
  }

  async _onChange(event) {
    const target = event.target;
    if (target.closest('[data-form="template"]')) {
      this._templateChanged = true;
      this._templateRevision += 1;
      if (
        target.matches('select[name="herhaling_type"]') &&
        ["wekelijks", "interval"].includes(target.value)
      ) {
        target.closest("form").querySelector(".template-options").open = true;
      }
    }
    if (target.matches('select[name="toewijzingsmodus"]')) {
      const form = target.closest("form");
      const inputs = form?.querySelectorAll(
        'input[name="toegewezen_user_ids"]',
      );
      const automatic = target.value === "wie_het_eerst_maalt";
      inputs?.forEach((input) => {
        input.disabled = automatic;
        if (automatic) input.checked = false;
      });
      if (target.value === "individueel") {
        let kept = false;
        inputs?.forEach((input) => {
          if (!input.checked) return;
          if (kept) input.checked = false;
          else kept = true;
        });
      }
      return;
    }
    if (
      target.matches('input[name="toegewezen_user_ids"]') &&
      target.checked &&
      target.closest("form")?.elements.namedItem("toewijzingsmodus")?.value ===
        "individueel"
    ) {
      for (const input of target
        .closest("form")
        .querySelectorAll('input[name="toegewezen_user_ids"]')) {
        if (input !== target) input.checked = false;
      }
      return;
    }
    if (target.matches("input[data-task-photo]")) {
      if (target.files?.[0]) {
        const label = target.closest("label");
        const span = label?.querySelector("span");
        if (span) span.textContent = `${target.files[0].name.slice(0, 18)} geselecteerd`;
        label?.classList.add("has-photo");
      }
      return;
    }
    if (target.matches('[data-action="toggle-todo"]')) {
      await this._todoService("update_item", {
        item: target.dataset.id,
        status: target.checked ? "completed" : "needs_action",
      });
    }
  }

  async _completeTask(instanceId) {
    const task = (this._data?.task_instances || []).find(
      (item) => this._taskId(item) === instanceId,
    );
    const file = this.shadowRoot.querySelector(
      `input[data-task-photo="${this._cssEscape(instanceId)}"]`,
    )?.files?.[0];
    if ((task?.foto_verplicht || task?.fotoRequired) && !file) {
      this._notify("Voeg eerst een foto toe bij deze taak.", true);
      return;
    }
    this._busy.add(`task:${instanceId}`);
    this._renderSafely();
    let fotoUrl = task?.foto_url || null;
    try {
      if (file) fotoUrl = await this._uploadPhoto(file, instanceId);
      await this._service(
        "taak_afmelden",
        { instance_id: instanceId, ...(fotoUrl ? { foto_url: fotoUrl } : {}) },
        "Taak afgemeld! Goed gedaan.",
        true,
      );
    } finally {
      this._busy.delete(`task:${instanceId}`);
      this._renderSafely();
    }
  }

  async _uploadPhoto(file, instanceId) {
    if (!file || !file.type?.startsWith("image/")) {
      throw new Error("Kies een geldige afbeelding.");
    }
    const body = new FormData();
    body.append("file", file);
    body.append("instance_id", instanceId);
    const fetchWithAuth = this._hass?.fetchWithAuth;
    if (typeof fetchWithAuth !== "function") {
      throw new Error("De foto-upload is niet beschikbaar in deze Home Assistant-sessie.");
    }
    const response = await fetchWithAuth("/api/familypoints/upload", {
      method: "POST",
      body,
    });
    if (!response?.ok) {
      let message = `Upload mislukt (${response?.status || "onbekend"}).`;
      try {
        const result = await response.json();
        message = result?.message || result?.error || message;
      } catch (_error) {
        // Keep the generic but useful upload message.
      }
      throw new Error(message);
    }
    const result = await response.json();
    if (!result?.foto_url) throw new Error("De upload gaf geen foto-URL terug.");
    return result.foto_url;
  }

  async _service(service, data, success, celebrate = false) {
    await this._hass.callService("familypoints", service, data);
    this._notify(success);
    if (celebrate) this._celebrate();
    this._eventData = null;
    window.setTimeout(() => {
      this._dirty = false;
      this._syncData();
      this._renderSafely();
    }, 250);
  }

  async _refreshTodo() {
    if (this._todoLoading || !this._hass?.callWS) return;
    this._todoLoading = true;
    try {
      const response = await this._hass.callWS({
        type: "todo/item/list",
        entity_id: "todo.familypoints_boodschappen",
      });
      this._todoItems = Array.isArray(response?.items)
        ? response.items
        : Array.isArray(response)
          ? response
          : [];
    } catch (_error) {
      if (this._todoItems === null) this._todoItems = [];
    } finally {
      this._todoLoading = false;
      this._renderSafely();
    }
  }

  async _todoService(service, data) {
    await this._hass.callService("todo", service, {
      entity_id: "todo.familypoints_boodschappen",
      ...data,
    });
    await this._refreshTodo();
  }

  async _searchPicnic(id) {
    if (!this._isParent()) throw new Error("Alleen een ouder kan boodschappen aan Picnic toevoegen.");
    if (this._picnicChoice) return;
    const entityId = this._config?.picnic_entity;
    const state = entityId && this._hass?.states?.[entityId];
    if (!state || ["unknown", "unavailable"].includes(state.state)) {
      throw new Error("De ingestelde Picnic-winkelwagen is niet beschikbaar.");
    }
    const item = (this._todoItems || []).find((entry) => entry.uid === id && entry.status !== "completed");
    const summary = String(item?.summary || item?.name || "").trim();
    if (!summary) throw new Error("Deze boodschap staat niet meer op de lijst.");
    const choice = { id, summary, loading: true, saving: false, blocked: false, products: [], selected: null, message: "" };
    this._picnicChoice = choice;
    this._render();
    try {
      const result = await this._hass.callApi("POST", "familypoints/picnic/search", { entity_id: entityId, query: summary });
      if (this._picnicChoice !== choice) return;
      if (!result?.config_entry_id || !Array.isArray(result.products)) throw new Error("Ongeldig antwoord van de Picnic-zoekfunctie.");
      choice.products = result.products.filter((product) => typeof product.id === "string" && product.id && typeof product.name === "string" && product.name);
    } catch (error) {
      if (this._picnicChoice !== choice) return;
      choice.message = `Zoeken mislukt: ${this._errorMessage(error)}`;
    }
    choice.loading = false;
    this._render();
  }

  async _approvePicnic() {
    const choice = this._picnicChoice;
    if (!choice || choice.loading || choice.saving || choice.blocked) return;
    if (!this._isParent()) throw new Error("Alleen een ouder kan boodschappen aan Picnic toevoegen.");
    if (!choice.products.some((product) => product.id === choice.selected)) return;
    if (!(this._todoItems || []).some((item) => item.uid === choice.id && item.status !== "completed")) {
      choice.message = "Deze boodschap staat niet meer open. Sluit dit venster en vernieuw de lijst.";
      choice.blocked = true;
      this._render();
      return;
    }
    choice.saving = true;
    this._render();
    try {
      await this._hass.callApi("POST", "familypoints/picnic/approve", { entity_id: this._config.picnic_entity, product_id: choice.selected });
    } catch (error) {
      choice.saving = false;
      choice.blocked = true;
      choice.message = `Toevoegen niet bevestigd: ${this._errorMessage(error)}. Controleer de Picnic-winkelwagen vóór je opnieuw probeert.`;
      this._render();
      return;
    }
    try {
      await this._todoService("update_item", { item: choice.id, status: "completed" });
    } catch (error) {
      choice.saving = false;
      choice.blocked = true;
      choice.message = `Product is toegevoegd aan Picnic, maar de boodschap kon niet worden afgevinkt: ${this._errorMessage(error)}. Vink deze handmatig af; voeg het product niet opnieuw toe.`;
      this._render();
      return;
    }
    this._picnicChoice = null;
    this._render();
    this._notify("Product toegevoegd aan Picnic en boodschap afgevinkt.");
  }

  async _clearTodos() {
    const completed = (this._todoItems || []).filter(
      (item) => item.status === "completed",
    );
    await Promise.all(
      completed.map((item) =>
        this._hass.callService("todo", "remove_item", {
          entity_id: "todo.familypoints_boodschappen",
          item: item.uid,
        }),
      ),
    );
    await this._refreshTodo();
  }

  async _saveQuickPoints(form) {
    const data = this._formObject(form);
    if (!data.ha_user_id || !data.reden) {
      this._notify("Kies een kind en vul een reden in.", true);
      return;
    }
    await this._service(
      "punten_aanpassen",
      {
        ha_user_id: data.ha_user_id,
        punten: Number(data.punten),
        reden: data.reden.trim(),
      },
      "Punten aangepast.",
      true,
    );
    form.reset();
  }

  async _saveTemplate(form) {
    if (this._templateSaving) return;
    if (!form.checkValidity()) {
      form.querySelector(".template-options").open = true;
      form.reportValidity();
      return;
    }
    const data = this._formObject(form);
    if (!data.titel?.trim()) {
      this._notify("Vul een titel in.", true);
      return;
    }
    const assigned = data.toegewezen_user_ids || [];
    const days = data.herhaling_dagen || [];
    const automaticAssignment =
      data.toewijzingsmodus === "wie_het_eerst_maalt";
    if (!automaticAssignment && !assigned.length) {
      this._notify("Kies minstens één gezinslid.", true);
      return;
    }
    if (data.herhaling_type === "wekelijks" && !days.length) {
      form.querySelector(".template-options").open = true;
      this._notify("Kies minstens één dag voor de wekelijkse taak.", true);
      return;
    }
    const templateId =
      data.template_id ||
      (globalThis.crypto?.randomUUID?.().replaceAll("-", "") ??
        `${Date.now()}${Math.random().toString(16).slice(2)}`);
    const payload = {
      template_id: templateId,
      titel: data.titel?.trim(),
      beschrijving: data.beschrijving?.trim() || "",
      icoon: data.icoon?.trim() || "mdi:checkbox-marked-outline",
      punten: Number(data.punten),
      toewijzingsmodus: data.toewijzingsmodus,
      toegewezen_user_ids: automaticAssignment
        ? []
        : Array.isArray(assigned)
          ? assigned
          : [assigned],
      goedkeuring_vereist: Boolean(data.goedkeuring_vereist),
      foto_verplicht: Boolean(data.foto_verplicht),
      ai_beoordeling_actief: Boolean(data.ai_beoordeling_actief),
      ai_criteria: data.ai_criteria?.trim() || "",
      direct_aanmaken:
        data.herhaling_type === "eenmalig" &&
        Boolean(data.direct_aanmaken),
      herhaling: {
        type: data.herhaling_type,
        tijd: data.herhaling_tijd || "17:00",
        dagen: Array.isArray(days) ? days : days ? [days] : [],
        interval_dagen: Number(data.interval_dagen || 1),
        verloop_beleid: data.verloop_beleid,
      },
    };
    const revision = this._templateRevision;
    const button = form.querySelector('[data-action="save-template"]');
    this._templateSaving = true;
    if (button) {
      button.disabled = true;
      button.textContent = "Opslaan…";
    }
    try {
      await this._service(
        "taak_sjabloon_opslaan",
        payload,
        payload.direct_aanmaken
          ? "Taak en sjabloon opgeslagen."
          : "Taaksjabloon opgeslagen.",
      );
      this._templateDraft = payload;
      this._setFormValue(form, "template_id", templateId);
      if (revision === this._templateRevision) this._templateChanged = false;
    } finally {
      this._templateSaving = false;
      if (button) {
        button.disabled = false;
        button.textContent = "Taak opslaan";
      }
    }
  }

  _restoreTemplateDraft() {
    if (!this._templateDraft) return;
    const form = this.shadowRoot.querySelector(
      '[data-form="template"]',
    );
    if (!form) return;
    const draft = this._templateDraft;
    this._setFormValue(form, "template_id", draft.template_id || "");
    for (const name of [
      "titel",
      "beschrijving",
      "icoon",
      "punten",
      "toewijzingsmodus",
      "ai_criteria",
    ]) {
      this._setFormValue(form, name, draft[name] ?? "");
    }
    this._setMultiValue(
      form,
      "toegewezen_user_ids",
      draft.toegewezen_user_ids || [],
    );
    for (const name of [
      "goedkeuring_vereist",
      "foto_verplicht",
      "ai_beoordeling_actief",
      "direct_aanmaken",
    ]) {
      const input = form.elements.namedItem(name);
      if (input) input.checked = Boolean(draft[name]);
    }
    const repeat = draft.herhaling || {};
    this._setFormValue(form, "herhaling_type", repeat.type || "eenmalig");
    this._setFormValue(form, "herhaling_tijd", repeat.tijd || "17:00");
    this._setFormValue(form, "interval_dagen", repeat.interval_dagen || 1);
    this._setFormValue(
      form,
      "verloop_beleid",
      repeat.verloop_beleid || "blijft_staan",
    );
    this._setMultiValue(form, "herhaling_dagen", repeat.dagen || []);
    const automatic = draft.toewijzingsmodus === "wie_het_eerst_maalt";
    for (const input of form.querySelectorAll(
      'input[name="toegewezen_user_ids"]',
    )) {
      input.disabled = automatic;
    }
  }

  async _saveReward(form) {
    const data = this._formObject(form);
    let visible = data.zichtbaar_voor_user_ids || [];
    visible = Array.isArray(visible) ? visible : [visible];
    await this._service(
      "beloning_opslaan",
      {
        ...(data.reward_id ? { reward_id: data.reward_id } : {}),
        titel: data.titel?.trim(),
        beschrijving: data.beschrijving?.trim() || "",
        icoon: data.icoon?.trim() || "mdi:gift-outline",
        kosten: Number(data.kosten),
        zichtbaar_voor_user_ids: visible.length ? visible : ["all"],
      },
      "Beloning opgeslagen.",
    );
    form.reset();
  }

  async _confirmDelete(message, service, data, success) {
    if (!window.confirm(message)) return;
    await this._service(service, data, success);
  }

  _fillTemplate(id) {
    const template = (this._data?.task_templates || []).find(
      (item) => this._templateId(item) === id,
    );
    if (!template) return;
    this._templateDraft = null;
    this._templateChanged = false;
    this._editingTemplate = true;
    this._render();
    const form = this.shadowRoot.querySelector('[data-form="template"]');
    if (!form) return;
    this._setFormValue(form, "template_id", id);
    for (const name of ["titel", "beschrijving", "icoon", "punten", "toewijzingsmodus", "ai_criteria"]) {
      this._setFormValue(form, name, template[name] ?? "");
    }
    this._setMultiValue(form, "toegewezen_user_ids", template.toegewezen_user_ids || []);
    const automatic = template.toewijzingsmodus === "wie_het_eerst_maalt";
    for (const input of form.querySelectorAll(
      'input[name="toegewezen_user_ids"]',
    )) {
      input.disabled = automatic;
      if (automatic) input.checked = false;
    }
    for (const name of ["goedkeuring_vereist", "foto_verplicht", "ai_beoordeling_actief"]) {
      const input = form.elements.namedItem(name);
      if (input) input.checked = Boolean(template[name]);
    }
    const repeat = template.herhaling || {};
    this._setFormValue(form, "herhaling_type", repeat.type || "eenmalig");
    this._setFormValue(form, "herhaling_tijd", repeat.tijd || "17:00");
    this._setFormValue(form, "interval_dagen", repeat.interval_dagen || 1);
    this._setFormValue(form, "verloop_beleid", repeat.verloop_beleid || "blijft_staan");
    for (const input of form.querySelectorAll('[name="herhaling_dagen"]')) {
      input.checked = (repeat.dagen || []).includes(input.value);
    }
  }

  _leaveTemplateEditor() {
    if (!this._editingTemplate) return true;
    if (this._templateSaving) {
      this._notify("Wacht tot de taak is opgeslagen.");
      return false;
    }
    if (this._templateChanged && !window.confirm("Niet-opgeslagen wijzigingen verlaten?")) {
      return false;
    }
    this._editingTemplate = false;
    this._templateChanged = false;
    this._templateDraft = null;
    return true;
  }

  _fillReward(id) {
    const reward = (this._data?.rewards || []).find(
      (item) => this._rewardId(item) === id,
    );
    if (!reward) return;
    const form = this.shadowRoot.querySelector('[data-form="reward"]');
    if (!form) return;
    this._setFormValue(form, "reward_id", id);
    for (const name of ["titel", "beschrijving", "icoon", "kosten"]) {
      this._setFormValue(form, name, reward[name] ?? "");
    }
    this._setMultiValue(form, "zichtbaar_voor_user_ids", reward.zichtbaar_voor_user_ids || ["all"]);
    form.closest("details")?.setAttribute("open", "");
    form.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  _setFormValue(form, name, value) {
    const input = form.elements.namedItem(name);
    if (input) input.value = value;
  }

  _setMultiValue(form, name, values) {
    const valuesArray = Array.isArray(values) ? values : [values];
    const control = form.elements.namedItem(name);
    if (control?.options) {
      for (const option of control.options) {
        option.selected = valuesArray.includes(option.value);
      }
      return;
    }
    for (const input of form.querySelectorAll(`[name="${name}"]`)) {
      input.checked = valuesArray.includes(input.value);
    }
  }

  _formObject(form) {
    const data = {};
    for (const [key, value] of new FormData(form).entries()) {
      if (data[key] === undefined) data[key] = value;
      else if (Array.isArray(data[key])) data[key].push(value);
      else data[key] = [data[key], value];
    }
    for (const checkbox of form.querySelectorAll('input[type="checkbox"]')) {
      if (checkbox.name && !Object.hasOwn(data, checkbox.name)) data[checkbox.name] = false;
    }
    return data;
  }

  _notify(message, error = false) {
    this._toast = message;
    clearTimeout(this._toastTimer);
    const toast = this.shadowRoot.querySelector(".toast");
    if (toast) {
      toast.textContent = message;
      toast.classList.add("show");
    }
    const status = this._editingTemplate
      ? this.shadowRoot.querySelector('[data-form="template"] .save-status span')
      : null;
    if (status) status.textContent = message;
    this._toastTimer = window.setTimeout(() => {
      this._toast = "";
      const currentToast = this.shadowRoot.querySelector(".toast");
      if (currentToast) {
        currentToast.textContent = "";
        currentToast.classList.remove("show");
      }
    }, 3600);
    if (error && this._hass?.callService) {
      this._dispatch("hass-notification", { message, type: "warning" });
    }
  }

  _celebrate() {
    const container = this.shadowRoot.querySelector(".confetti");
    if (!container) return;
    const colors = ["#f59e0b", "#22c55e", "#3b82f6", "#ec4899", "#8b5cf6"];
    container.innerHTML = Array.from(
      { length: 18 },
      (_, index) =>
        `<i style="--x:${(index * 29) % 100}%;--delay:${(index % 6) * 45}ms;--color:${colors[index % colors.length]}"></i>`,
    ).join("");
    window.setTimeout(() => {
      if (container) container.innerHTML = "";
    }, 1600);
  }

  _dispatch(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail, bubbles: true, composed: true }));
  }

  _mediaUrl(url) {
    if (!url || /^(https?:|data:|blob:)/i.test(url)) return url || "";
    if (url.startsWith("/")) return url;
    return `/${url}`;
  }

  _empty(icon, title, text) {
    return `<div class="empty-state compact-empty"><ha-icon icon="${icon}"></ha-icon><h3>${this._escape(title)}</h3><p>${this._escape(text)}</p></div>`;
  }

  _ledgerIcon(type) {
    return {
      taak: "mdi:check-circle-outline",
      bonus: "mdi:star-plus-outline",
      straf: "mdi:star-minus-outline",
      beloning: "mdi:gift-outline",
    }[type] || "mdi:history";
  }

  _humanize(value) {
    return String(value || "")
      .replaceAll("_", " ")
      .replace(/^./, (char) => char.toUpperCase());
  }

  _number(value, fallback = 0) {
    const number = Number(value);
    return Number.isFinite(number) ? number : fallback;
  }

  _formatDate(value) {
    if (!value) return "onbekend moment";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat("nl-NL", {
      day: "numeric",
      month: "short",
      hour: "numeric",
      minute: "2-digit",
    }).format(date);
  }

  _safeColor(value) {
    const color = String(value || "");
    return /^#[\da-f]{3,8}$/i.test(color) ||
      /^(?:rgb|hsl)a?\([\d\s.,%+-]+\)$/i.test(color)
      ? color
      : "#3b82f6";
  }

  _escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  _attr(value) {
    return this._escape(value);
  }

  _cssEscape(value) {
    if (window.CSS?.escape) return window.CSS.escape(String(value));
    return String(value).replaceAll("\\", "\\\\").replaceAll('"', '\\"');
  }

  _errorMessage(error) {
    if (error?.body?.message) return error.body.message;
    return error?.message || "Er ging iets mis. Probeer het opnieuw.";
  }

  _styles() {
    return `
      :host {
        display: block;
        color: var(--primary-text-color);
        font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif);
        --fp-accent: #3b82f6;
        --fp-green: #16a34a;
        --fp-red: #dc2626;
        --fp-amber: #d97706;
      }
      * { box-sizing: border-box; }
      ha-card {
        min-height: 420px;
        overflow: hidden;
        position: relative;
        border-radius: 20px;
        background: var(--ha-card-background, var(--card-background-color));
        box-shadow: var(--ha-card-box-shadow, 0 2px 12px rgba(0,0,0,.08));
      }
      button, input, textarea, select { font: inherit; }
      button { cursor: pointer; }
      button:disabled { cursor: not-allowed; opacity: .48; }
      h1,h2,h3,p { margin-top: 0; }
      h1 { margin-bottom: 4px; font-size: clamp(1.45rem, 5vw, 2rem); }
      h2 { margin-bottom: 0; font-size: 1.22rem; }
      h3 { margin-bottom: 3px; font-size: 1rem; }
      p { color: var(--secondary-text-color); line-height: 1.48; }
      .content { padding: 18px 18px 92px; min-height: 430px; }
      .content > section + section { margin-top: 24px; }
      .eyebrow {
        display: block; color: var(--secondary-text-color); font-size: .72rem;
        font-weight: 700; letter-spacing: .09em; text-transform: uppercase; margin-bottom: 4px;
      }
      .page-header { margin-bottom: 18px; }
      .page-header p { margin-bottom: 0; }
      .profile {
        padding: 18px; border-radius: 20px; color: white;
        background: linear-gradient(135deg, var(--member-accent, var(--fp-accent)), color-mix(in srgb, var(--member-accent, var(--fp-accent)) 55%, #172554));
        box-shadow: 0 10px 30px color-mix(in srgb, var(--member-accent, var(--fp-accent)) 25%, transparent);
      }
      .profile-top { display: flex; align-items: center; gap: 12px; }
      .profile h1 { color: white; font-size: 1.3rem; margin: 0; }
      .profile .eyebrow { color: rgba(255,255,255,.8); }
      .avatar {
        display: grid; place-items: center; width: 54px; height: 54px; border-radius: 50%;
        background: rgba(255,255,255,.2); flex: 0 0 auto;
      }
      .avatar ha-icon { --mdc-icon-size: 30px; }
      .points { margin-left: auto; display: grid; grid-template-columns: auto auto; align-items: center; column-gap: 5px; text-align: right; }
      .points strong { font-size: 1.65rem; line-height: 1; }
      .points small { grid-column: 1 / -1; opacity: .8; }
      .goal { margin-top: 18px; }
      .goal-copy { display: flex; justify-content: space-between; gap: 10px; font-size: .88rem; }
      .progress { height: 9px; border-radius: 10px; overflow: hidden; background: rgba(255,255,255,.25); margin: 8px 0 4px; }
      .progress i { display: block; height: 100%; border-radius: inherit; background: white; transition: width .7s ease; }
      .goal small { opacity: .8; }
      .goal-hint { margin: 14px 0 0; color: rgba(255,255,255,.9); font-size: .88rem; }
      .section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 12px; }
      .count-pill, .tab .badge, .subtabs b {
        min-width: 25px; height: 25px; display: inline-grid; place-items: center;
        border-radius: 999px; font-size: .76rem; font-weight: 800; color: white; background: var(--fp-accent);
      }
      .count-pill.amber { background: var(--fp-amber); }
      .count-pill.red { background: var(--fp-red); }
      .task-list, .admin-section, .ledger { display: grid; gap: 10px; }
      .task-card, .claim-card, .approval-card, .leader-row, .manage-row, .ledger-row, .todo-item {
        display: flex; gap: 12px; border: 1px solid var(--divider-color);
        background: var(--card-background-color, var(--ha-card-background)); border-radius: 16px; padding: 14px;
      }
      .completed-task { align-items: center; flex-wrap: wrap; }
      .task-card.rejected { border-color: color-mix(in srgb, var(--fp-red) 55%, var(--divider-color)); }
      .item-icon, .reward-icon, .ledger-icon {
        width: 42px; height: 42px; flex: 0 0 auto; display: grid; place-items: center;
        border-radius: 13px; color: var(--fp-accent); background: color-mix(in srgb, var(--fp-accent) 14%, transparent);
      }
      .item-icon.waiting { color: var(--fp-amber); background: color-mix(in srgb, var(--fp-amber) 14%, transparent); }
      .item-body { flex: 1; min-width: 0; }
      .item-body > p { margin-bottom: 8px; font-size: .9rem; }
      .title-row, .goal-copy { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
      .points-chip, .status {
        white-space: nowrap; font-size: .76rem; font-weight: 800; border-radius: 999px; padding: 5px 8px;
        color: var(--fp-amber); background: color-mix(in srgb, var(--fp-amber) 13%, transparent);
      }
      .status.waiting { color: var(--fp-amber); }
      .shared { display: flex; gap: 5px; align-items: center; font-weight: 600; color: var(--fp-accent); }
      .task-actions, .action-row, .reward-actions, .form-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
      button, .camera-button {
        min-height: 48px; border: 0; border-radius: 13px; padding: 10px 14px; display: inline-flex;
        align-items: center; justify-content: center; gap: 7px; font-weight: 700;
      }
      button.primary { color: white; background: var(--primary-color, var(--fp-accent)); }
      button.success { color: white; background: var(--fp-green); }
      button.danger { color: white; background: var(--fp-red); }
      button.secondary { color: var(--primary-text-color); border: 1px solid var(--divider-color); background: transparent; }
      button.wide { width: 100%; }
      .camera-button { color: var(--primary-text-color); border: 1px dashed var(--divider-color); background: transparent; }
      .camera-button.required { border-color: var(--fp-amber); color: var(--fp-amber); }
      .camera-button.has-photo { border-style: solid; border-color: var(--fp-green); color: var(--fp-green); }
      .camera-button input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
      .warning-strip { display: flex; gap: 8px; padding: 9px; border-radius: 10px; color: var(--fp-red); background: color-mix(in srgb, var(--fp-red) 10%, transparent); font-size: .84rem; margin-bottom: 10px; }
      .thumb { width: 110px; max-height: 75px; object-fit: cover; border-radius: 10px; margin-top: 4px; }
      .compact { align-items: center; }
      .segmented { display: flex; gap: 5px; padding: 5px; background: var(--secondary-background-color); border-radius: 14px; margin-bottom: 24px; }
      .segmented button { flex: 1; min-height: 42px; padding: 8px; background: transparent; color: var(--secondary-text-color); }
      .segmented button.selected { color: white; background: var(--primary-color, var(--fp-accent)); box-shadow: 0 2px 8px rgba(0,0,0,.15); }
      .podium { display: flex; align-items: flex-end; justify-content: center; gap: 8px; min-height: 205px; }
      .podium-person { text-align: center; min-width: 0; flex: 1; max-width: 150px; display: flex; flex-direction: column; align-items: center; }
      .podium-person.place-1 { order: 2; }
      .podium-person.place-2 { order: 1; }
      .podium-person.place-3 { order: 3; }
      .podium-avatar, .mini-avatar {
        display: grid; place-items: center; border-radius: 50%; background: var(--member-accent); color: white;
        width: 70px; height: 70px; font-size: 1.7rem; font-weight: 800; border: 4px solid color-mix(in srgb, var(--member-accent) 35%, white);
      }
      .place-1 .podium-avatar { width: 86px; height: 86px; }
      .medal { font-size: 1.6rem; margin-bottom: 5px; }
      .podium-person h3 { margin: 9px 0 0; width: 100%; overflow: hidden; text-overflow: ellipsis; }
      .podium-person strong { font-size: 1.1rem; }
      .podium-person small { color: var(--secondary-text-color); }
      .leader-list { display: grid; gap: 8px; margin-top: 24px; }
      .leader-row { align-items: center; }
      .rank { width: 22px; font-weight: 800; text-align: center; }
      .mini-avatar { width: 38px; height: 38px; font-size: .95rem; border: 0; }
      .leader-data { flex: 1; min-width: 0; }
      .leader-data > div:first-child { display: flex; justify-content: space-between; gap: 10px; }
      .progress.small { height: 6px; background: var(--secondary-background-color); }
      .progress.small i { background: var(--fp-accent); }
      .reward-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
      .reward-card {
        position: relative; padding: 18px; border: 1px solid var(--divider-color); border-radius: 18px;
        display: flex; flex-direction: column; background: var(--card-background-color, var(--ha-card-background));
      }
      .reward-card.selected-goal { border-color: var(--fp-amber); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fp-amber) 20%, transparent); }
      .goal-label { position: absolute; top: 12px; right: 12px; font-size: .72rem; font-weight: 800; color: var(--fp-amber); }
      .reward-icon { width: 54px; height: 54px; color: var(--fp-amber); background: color-mix(in srgb, var(--fp-amber) 14%, transparent); }
      .reward-icon ha-icon { --mdc-icon-size: 30px; }
      .reward-card h3 { margin-top: 14px; font-size: 1.1rem; }
      .reward-cost { margin-top: auto; font-size: 1.2rem; }
      .reward-actions { margin-top: 14px; display: grid; }
      .quick-add {
        display: flex; align-items: center; gap: 8px; padding: 7px; margin-bottom: 16px;
        border: 1px solid var(--divider-color); border-radius: 16px; background: var(--secondary-background-color);
      }
      .quick-add > ha-icon { margin-left: 8px; color: var(--secondary-text-color); }
      .quick-add input { min-width: 0; flex: 1; height: 48px; border: 0; outline: 0; background: transparent; color: var(--primary-text-color); }
      .todo-list { display: grid; gap: 7px; }
      .todo-item { align-items: center; min-height: 58px; padding: 9px 10px; }
      .picnic-button { min-height: 40px; padding: 6px 9px; }
      .picnic-choice { display: grid; gap: 8px; padding: 16px; margin: 12px 0; border: 1px solid var(--divider-color, #ddd); border-radius: 12px; }
      .picnic-choice h2, .picnic-choice p { margin: 0; }
      .picnic-product { display: flex; justify-content: space-between; gap: 12px; width: 100%; text-align: left; padding: 12px; border: 1px solid var(--divider-color, #ddd); border-radius: 8px; background: var(--card-background-color, white); color: inherit; }
      .picnic-product.selected { border: 2px solid var(--primary-color, #03a9f4); }
      .picnic-actions { display: flex; flex-wrap: wrap; gap: 8px; }
      .todo-item.done span { text-decoration: line-through; color: var(--secondary-text-color); }
      .check-row { display: flex; align-items: center; gap: 11px; flex: 1; font-weight: 600; cursor: pointer; }
      input[type="checkbox"], input[type="radio"] { accent-color: var(--primary-color, var(--fp-accent)); }
      .check-row input { width: 22px; height: 22px; }
      .icon-button { min-height: 40px; width: 40px; padding: 7px; color: var(--secondary-text-color); background: transparent; border: 0; }
      .danger-icon { color: var(--fp-red); }
      .clear-completed { margin-top: 14px; width: 100%; }
      .subtabs { display: flex; overflow-x: auto; gap: 7px; padding-bottom: 12px; scrollbar-width: thin; }
      .subtabs button { min-height: 46px; white-space: nowrap; color: var(--secondary-text-color); background: var(--secondary-background-color); }
      .subtabs button.selected { color: white; background: var(--primary-color, var(--fp-accent)); }
      .subtabs b { min-width: 20px; height: 20px; background: var(--fp-red); }
      .approval-card { align-items: stretch; padding: 0; overflow: hidden; }
      .approval-media { width: 36%; min-width: 130px; background: var(--secondary-background-color); }
      .photo-button, .no-photo { width: 100%; height: 100%; min-height: 180px; padding: 0; border-radius: 0; position: relative; background: var(--secondary-background-color); }
      .photo-button img { width: 100%; height: 100%; object-fit: cover; position: absolute; inset: 0; }
      .photo-button span { z-index: 1; align-self: flex-end; width: 100%; padding: 8px; color: white; background: rgba(0,0,0,.55); }
      .no-photo { display: grid; place-content: center; text-align: center; color: var(--secondary-text-color); }
      .approval-info { padding: 16px; flex: 1; min-width: 0; }
      .approval-info > p { font-size: .84rem; }
      .ai-judgement { display: flex; gap: 9px; padding: 11px; border-radius: 11px; margin: 10px 0; font-size: .84rem; background: var(--secondary-background-color); }
      .ai-judgement > div { min-width: 0; }
      .ai-judgement span { display: block; color: var(--secondary-text-color); }
      .ai-judgement p { margin: 5px 0 0; font-size: .82rem; }
      .ai-goedgekeurd { border-left: 4px solid var(--fp-green); }
      .ai-afgekeurd { border-left: 4px solid var(--fp-red); }
      .ai-twijfelgeval { border-left: 4px solid var(--fp-amber); }
      .form-card, .editor {
        border: 1px solid var(--divider-color); border-radius: 16px; padding: 16px; background: var(--card-background-color, var(--ha-card-background));
      }
      .form-intro { display: flex; gap: 12px; margin-bottom: 18px; }
      .form-intro > ha-icon { color: var(--fp-amber); --mdc-icon-size: 34px; }
      .form-intro h2 { margin-bottom: 5px; }
      .form-intro p { margin: 0; }
      .field { display: grid; align-content: start; align-self: start; gap: 6px; margin-bottom: 14px; }
      .field > span, .point-picker legend, .weekday-picker legend, .member-picker legend { font-size: .8rem; font-weight: 700; }
      .field input, .field textarea, .field select {
        width: 100%; min-height: 44px; border: 1px solid var(--divider-color); border-radius: 11px;
        padding: 10px 11px; color: var(--primary-text-color); background: var(--card-background-color, var(--ha-card-background));
      }
      .field select:not([multiple]) { height: 44px; min-height: 44px; max-height: 44px; }
      .field textarea { resize: vertical; }
      .field small { color: var(--secondary-text-color); }
      .point-picker { display: flex; gap: 8px; padding: 0; border: 0; margin-bottom: 16px; }
      .point-picker legend { margin-bottom: 7px; }
      .point-option input { position: absolute; opacity: 0; }
      .point-option span {
        display: grid; place-items: center; min-width: 54px; height: 48px; border-radius: 12px;
        border: 1px solid var(--divider-color); font-weight: 800;
      }
      .point-option input:checked + span { color: white; background: var(--fp-green); border-color: var(--fp-green); }
      .point-option.minus input:checked + span { background: var(--fp-red); border-color: var(--fp-red); }
      .claim-card { align-items: center; }
      .claim-card h3 { margin-bottom: 3px; }
      .claim-card p { margin: 0; font-size: .87rem; }
      .claim-card .item-body { flex: 1; }
      .manage-list { display: grid; gap: 8px; margin-bottom: 12px; }
      .open-task-overview { display: grid; gap: 8px; }
      .today-task-row { display: flex; align-items: center; gap: 11px; min-height: 62px; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 14px; background: var(--card-background-color, var(--ha-card-background)); }
      .today-task-icon { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 11px; color: var(--fp-accent); background: color-mix(in srgb, var(--fp-accent) 12%, transparent); }
      .today-task-copy { flex: 1; min-width: 0; display: grid; gap: 3px; }
      .today-task-copy span { color: var(--secondary-text-color); font-size: .84rem; overflow-wrap: anywhere; }
      .today-task-row strong { white-space: nowrap; color: var(--fp-amber); }
      .shared-chip { white-space: nowrap; padding: 4px 7px; border-radius: 999px; font-size: .72rem; font-weight: 800; color: var(--fp-accent); background: color-mix(in srgb, var(--fp-accent) 12%, transparent); }
      .manage-row { align-items: center; padding: 9px 12px; }
      .manage-row > ha-icon { color: var(--fp-accent); }
      .manage-row > div { flex: 1; display: grid; }
      .manage-row small, .muted { color: var(--secondary-text-color); }
      .editor { margin-top: 10px; padding: 0; overflow: hidden; }
      .editor summary { min-height: 48px; list-style: none; cursor: pointer; display: flex; align-items: center; gap: 9px; padding: 12px 15px; font-weight: 800; }
      .editor summary::-webkit-details-marker { display: none; }
      .form-grid { padding: 16px; border-top: 1px solid var(--divider-color); display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px; }
      .form-grid .span-2 { grid-column: 1 / -1; }
      .check-field { min-height: 48px; display: flex; align-items: center; gap: 8px; font-size: .9rem; }
      .check-field input { width: 20px; height: 20px; }
      .weekday-picker { display: flex; flex-wrap: wrap; gap: 6px; border: 0; margin: 0 0 14px; padding: 0; }
      .weekday-picker legend { width: 100%; margin-bottom: 6px; }
      .weekday-picker input { position: absolute; opacity: 0; }
      .weekday-picker span { display: grid; place-items: center; width: 40px; height: 40px; border: 1px solid var(--divider-color); border-radius: 10px; text-transform: uppercase; font-size: .75rem; font-weight: 800; }
      .weekday-picker input:checked + span { color: white; background: var(--fp-accent); border-color: var(--fp-accent); }
      .member-picker { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 8px; border: 0; margin: 0 0 14px; padding: 0; }
      .member-picker legend, .member-picker small { width: 100%; }
      .member-picker small { color: var(--secondary-text-color); margin: -2px 0 4px; }
      .member-picker label { position: relative; flex: 1 1 140px; z-index: 0; }
      .member-picker input { position: absolute; opacity: 0; }
      .member-picker span { min-height: 48px; display: flex; align-items: center; justify-content: center; gap: 7px; padding: 8px 10px; border: 1px solid var(--divider-color); border-radius: 11px; font-weight: 700; cursor: pointer; }
      .member-picker input:checked + span { color: white; background: var(--fp-accent); border-color: var(--fp-accent); }
      .form-actions { position: relative; z-index: 1; justify-content: flex-end; margin: 4px 0 0; }
      .admin-workspace { max-width: 920px; margin: 0 auto; display: grid; gap: 18px; }
      .builder-section { border: 1px solid var(--divider-color); border-radius: 18px; padding: 16px; background: var(--card-background-color, var(--ha-card-background)); }
      .builder-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
      .builder-heading h2 { margin: 0; }
      .template-list { margin-top: 16px; }
      .template-options { margin: 4px 0 16px; border: 1px solid var(--divider-color); border-radius: 12px; padding: 0 12px; }
      .template-options summary { cursor: pointer; min-height: 48px; display: flex; align-items: center; font-weight: 700; }
      .template-options[open] summary { margin-bottom: 12px; }
      .builder-empty { min-height: 60px; display: flex; align-items: center; gap: 10px; padding: 12px 14px; margin-bottom: 14px; border: 1px dashed var(--divider-color); border-radius: 13px; color: var(--secondary-text-color); }
      .builder-form { display: block; }
      .builder-step { display: grid; grid-template-columns: 34px minmax(0, 1fr); gap: 12px; padding: 16px 0; border-top: 1px solid var(--divider-color); }
      .step-number { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; color: white; background: var(--fp-accent); font-weight: 800; }
      .step-content { min-width: 0; }
      .step-content h3 { margin: 4px 0 14px; font-size: 1.05rem; }
      .plain-field { display: grid; gap: 6px; margin: 0 0 14px; min-width: 0; }
      .plain-field > span { font-size: .82rem; font-weight: 700; }
      .plain-field input, .plain-field textarea, .plain-field select {
        display: block; width: 100%; min-width: 0; min-height: 46px; border: 1px solid var(--divider-color);
        border-radius: 11px; padding: 10px 12px; color: var(--primary-text-color);
        background: var(--card-background-color, var(--ha-card-background));
      }
      .plain-field textarea { resize: vertical; }
      .plain-field small { color: var(--secondary-text-color); }
      .two-fields { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
      .builder-form .member-picker { display: block; width: 100%; margin: 4px 0 16px; }
      .builder-form .member-picker small { display: block; margin: 4px 0 10px; }
      .member-picker-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: 8px; }
      .builder-form .member-picker label {
        display: flex; align-items: center; gap: 9px; min-width: 0; min-height: 52px;
        padding: 9px 11px; border: 1px solid var(--divider-color); border-radius: 12px;
        cursor: pointer;
      }
      .builder-form .member-picker label:has(input:checked) {
        color: white; background: var(--fp-accent); border-color: var(--fp-accent);
      }
      .builder-form .member-picker input {
        position: static; width: 20px; height: 20px; opacity: 1; margin: 0;
        accent-color: var(--fp-accent); flex: 0 0 auto;
      }
      .builder-form .member-picker span {
        min-height: 0; display: flex; align-items: center; justify-content: flex-start; gap: 7px;
        padding: 0; border: 0; font-weight: 700;
      }
      .builder-form .member-picker input:checked + span { color: inherit; background: transparent; }
      .option-stack { display: grid; gap: 8px; margin: 4px 0 16px; }
      .option-stack label { display: flex; align-items: flex-start; gap: 10px; min-height: 56px; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 12px; }
      .option-stack input { width: 20px; height: 20px; margin-top: 2px; flex: 0 0 auto; }
      .option-stack span { display: grid; gap: 2px; min-width: 0; }
      .option-stack small { color: var(--secondary-text-color); line-height: 1.35; }
      .builder-form .weekday-picker { padding: 2px 0 16px; }
      .save-status { display: flex; align-items: flex-start; gap: 9px; padding: 11px 13px; border-radius: 12px; color: var(--secondary-text-color); background: var(--secondary-background-color); }
      .save-status ha-icon { flex: 0 0 auto; color: var(--fp-accent); }
      .builder-actions { display: flex; justify-content: flex-end; gap: 10px; padding-top: 14px; }
      .builder-actions button { min-width: 150px; }
      .compact-builder { padding-top: 4px; }
      .ledger-row { align-items: center; padding: 10px 12px; }
      .ledger-icon { width: 36px; height: 36px; color: var(--fp-green); background: color-mix(in srgb, var(--fp-green) 12%, transparent); }
      .ledger-icon.negative { color: var(--fp-red); background: color-mix(in srgb, var(--fp-red) 12%, transparent); }
      .ledger-row > div:nth-child(2) { flex: 1; display: grid; min-width: 0; }
      .ledger-row small { color: var(--secondary-text-color); }
      .positive-text { color: var(--fp-green); }
      .negative-text { color: var(--fp-red); }
      .empty-state { display: grid; justify-items: center; text-align: center; padding: 50px 20px; }
      .empty-state > ha-icon { --mdc-icon-size: 56px; color: var(--secondary-text-color); margin-bottom: 12px; }
      .empty-state h3, .empty-state p { margin-bottom: 5px; }
      .compact-empty { padding: 28px 16px; border: 1px dashed var(--divider-color); border-radius: 16px; }
      .compact-empty > ha-icon { --mdc-icon-size: 38px; }
      .centered { text-align: center; }
      .loading { display: flex; justify-content: center; align-items: center; gap: 8px; padding: 30px; color: var(--secondary-text-color); }
      .loading ha-icon { animation: spin 1s linear infinite; }
      .tabbar {
        position: absolute; inset: auto 0 0; height: 76px; display: flex; padding: 7px 7px max(7px, env(safe-area-inset-bottom));
        background: var(--ha-card-background, var(--card-background-color)); border-top: 1px solid var(--divider-color);
        backdrop-filter: blur(16px); z-index: 5;
      }
      .tab {
        position: relative; min-width: 0; flex: 1; min-height: 58px; flex-direction: column; gap: 3px;
        padding: 5px 2px; border-radius: 12px; color: var(--secondary-text-color); background: transparent;
        font-size: .69rem; font-weight: 700;
      }
      .tab.active { color: var(--primary-color, var(--fp-accent)); background: color-mix(in srgb, var(--primary-color, var(--fp-accent)) 10%, transparent); }
      .tab ha-icon { --mdc-icon-size: 23px; }
      .tab .badge { position: absolute; top: 0; right: max(3px, 15%); min-width: 18px; height: 18px; font-size: .65rem; background: var(--fp-red); }
      .toast {
        position: absolute; z-index: 20; left: 50%; bottom: 86px; max-width: calc(100% - 28px);
        padding: 10px 14px; border-radius: 12px; color: white; background: #202124;
        box-shadow: 0 5px 18px rgba(0,0,0,.28); opacity: 0; transform: translate(-50%, 12px);
        pointer-events: none; transition: .2s ease; font-size: .88rem; text-align: center;
      }
      .toast.show { opacity: 1; transform: translate(-50%, 0); }
      .confetti { position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 30; }
      .confetti i { position: absolute; left: var(--x); top: -12px; width: 8px; height: 14px; background: var(--color); animation: confetti-fall 1.2s var(--delay) ease-out forwards; }
      .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0,0,0,0); }
      @keyframes confetti-fall { to { transform: translateY(440px) rotate(720deg); opacity: 0; } }
      @keyframes spin { to { transform: rotate(360deg); } }
      @media (max-width: 560px) {
        .content { padding: 12px 12px 88px; }
        .builder-section { padding: 13px; }
        .builder-step { grid-template-columns: 1fr; }
        .step-number { width: 30px; height: 30px; }
        .two-fields { grid-template-columns: 1fr; gap: 0; }
        .member-picker-grid { grid-template-columns: 1fr 1fr; }
        .builder-actions { flex-direction: column-reverse; }
        .builder-actions button { width: 100%; }
        .profile { padding: 15px; }
        .task-card { padding: 12px; }
        .task-actions > button, .task-actions > label { flex: 1; }
        .approval-card { flex-direction: column; }
        .approval-media { width: 100%; min-height: 170px; max-height: 230px; }
        .photo-button, .no-photo { min-height: 170px; }
        .approval-info { padding: 14px; }
        .form-grid { grid-template-columns: 1fr; }
        .form-grid .span-2 { grid-column: 1; }
        .point-option span { min-width: 46px; }
        .claim-card { align-items: stretch; flex-wrap: wrap; }
        .claim-card > button { width: 100%; }
        .tab span { font-size: .62rem; }
      }
      @media (prefers-reduced-motion: reduce) {
        *, *::before, *::after { animation-duration: .01ms !important; transition-duration: .01ms !important; }
      }
    `;
  }
}

class FamilyPointsTasksCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._busy = new Set();
    this._toast = "";
  }

  setConfig(config = {}) {
    this._config = {
      title: "Actieve taken",
      max_items: 10,
      show_waiting: true,
      show_header: true,
      ...config,
    };
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 3;
  }

  connectedCallback() {
    if (!this._bound) this._bind();
    this._render();
  }

  disconnectedCallback() {
    this._bound = false;
  }

  _bind() {
    this.shadowRoot.addEventListener("click", (event) =>
      this._onClick(event),
    );
    this.shadowRoot.addEventListener("change", (event) =>
      this._onChange(event),
    );
    this._bound = true;
  }

  _snapshot() {
    const snapshot = { members: [], task_instances: [] };
    const states = Object.values(this._hass?.states || {});
    for (const state of states) {
      if (!state?.entity_id?.startsWith("sensor.familypoints_")) continue;
      const attrs = state.attributes || {};
      for (const candidate of [
        attrs.familypoints_data,
        attrs.coordinator_data,
        attrs.data,
      ]) {
        if (candidate?.members) {
          snapshot.members =
            this._mergeCollection(snapshot.members, candidate.members);
        }
        if (candidate?.task_instances) {
          snapshot.task_instances =
            this._mergeCollection(
              snapshot.task_instances,
              candidate.task_instances,
            );
        }
      }
    }
    snapshot.members = this._asList(snapshot.members);
    snapshot.task_instances = this._asList(snapshot.task_instances);
    return snapshot;
  }

  _mergeCollection(existing, incoming) {
    if (Array.isArray(incoming)) {
      const result = new Map(
        this._asList(existing).map((item, index) => [
          item?.instance_id ||
            item?.ha_user_id ||
            item?.id ||
            index,
          item,
        ]),
      );
      incoming.forEach((item, index) => {
        result.set(
          item?.instance_id ||
            item?.ha_user_id ||
            item?.id ||
            index,
          item,
        );
      });
      return [...result.values()];
    }
    if (incoming && typeof incoming === "object") {
      return { ...this._toObject(existing), ...incoming };
    }
    return incoming;
  }

  _toObject(value) {
    if (Array.isArray(value)) {
      return Object.fromEntries(
        value.map((item, index) => [
          item?.instance_id ||
            item?.ha_user_id ||
            item?.id ||
            index,
          item,
        ]),
      );
    }
    return value && typeof value === "object" ? value : {};
  }

  _asList(value) {
    if (!value) return [];
    if (Array.isArray(value)) return value.filter(Boolean);
    if (typeof value === "object") {
      return Object.entries(value)
        .map(([key, item]) =>
          item && typeof item === "object"
            ? {
                ...item,
                id: item.id || item.instance_id || key,
              }
            : item,
        )
        .filter(Boolean);
    }
    return [];
  }

  _activeTasks() {
    const userId = this._hass?.user?.id;
    const snapshot = this._snapshot();
    return snapshot.task_instances.filter((task) => {
      const ids = this._asList(task.toegewezen_user_ids);
      const visible =
        task.toegewezen_aan_user_id === userId ||
        ids.includes(userId) ||
        ids.length === 0 ||
        ids.includes("all");
      const status = task.status || "";
      return (
        visible &&
        (status === "open" ||
          (this._config.show_waiting !== false &&
            status === "wacht_op_goedkeuring"))
      );
    });
  }

  _render() {
    if (!this._hass) return;
    const tasks = this._activeTasks();
    const limit = Number(this._config.max_items);
    const visibleTasks =
      Number.isFinite(limit) && limit > 0 ? tasks.slice(0, limit) : tasks;
    const title = this._escape(this._config.title || "Actieve taken");

    this.shadowRoot.innerHTML = `
      <style>${this._styles()}</style>
      <ha-card aria-label="${title}">
        ${
          this._config.show_header !== false
            ? `<header>
                <div>
                  <span class="eyebrow">FamilyPoints</span>
                  <h2>${title}</h2>
                </div>
                <span class="count">${tasks.length}</span>
              </header>`
            : ""
        }
        ${
          visibleTasks.length
            ? `<div class="tasks">${visibleTasks
                .map((task) => this._renderTask(task))
                .join("")}</div>`
            : `<div class="empty">
                <ha-icon icon="mdi:party-popper"></ha-icon>
                <span>Helemaal klaar!</span>
              </div>`
        }
        ${tasks.length > visibleTasks.length
          ? `<div class="remaining">Nog ${tasks.length - visibleTasks.length} taken</div>`
          : ""}
        <div class="toast ${this._toast ? "show" : ""}" role="status" aria-live="polite">
          ${this._escape(this._toast)}
        </div>
      </ha-card>`;
  }

  _renderTask(task) {
    const id = this._attr(task.instance_id || task.id || "");
    const waiting = task.status === "wacht_op_goedkeuring";
    const busy = this._busy.has(`task:${id}`);
    const photoRequired = Boolean(task.foto_verplicht || task.fotoRequired);
    return `
      <article class="task ${waiting ? "waiting" : ""}">
        <div class="icon">
          <ha-icon icon="${this._attr(task.icoon || "mdi:checkbox-marked-circle-outline")}"></ha-icon>
        </div>
        <div class="copy">
          <h3>${this._escape(task.titel || "Taak")}</h3>
          ${
            waiting
              ? `<span class="status"><ha-icon icon="mdi:timer-sand"></ha-icon>Wacht op goedkeuring</span>`
              : task.beschrijving
                ? `<p>${this._escape(task.beschrijving)}</p>`
                : ""
          }
        </div>
        ${
          waiting
            ? ""
            : `
              <label class="camera" title="${photoRequired ? "Een foto is verplicht" : "Voeg foto toe"}">
                <input type="file" accept="image/*" capture="environment" data-task-photo="${id}">
                <ha-icon icon="mdi:camera-outline"></ha-icon>
              </label>
              <button data-action="complete-task" data-id="${id}" ${busy ? "disabled" : ""}>
                <ha-icon icon="${busy ? "mdi:loading" : "mdi:check"}"></ha-icon>
                ${busy ? "Bezig" : "Klaar"}
              </button>`
        }
        ${
          waiting
            ? ""
            : `<strong class="points">+${this._number(task.punten)} ptn</strong>`
        }
      </article>`;
  }

  async _onClick(event) {
    const control = event.target.closest("[data-action]");
    if (!control || control.disabled) return;
    if (control.dataset.action !== "complete-task") return;
    await this._completeTask(control.dataset.id);
  }

  _onChange(event) {
    const target = event.target;
    if (!target.matches("input[data-task-photo]")) return;
    if (target.files?.[0]) {
      target.closest("label")?.classList.add("selected");
    }
  }

  async _completeTask(instanceId) {
    const task = this._snapshot().task_instances.find(
      (item) => String(item.instance_id || item.id || "") === String(instanceId),
    );
    const file = this.shadowRoot.querySelector(
      `input[data-task-photo="${this._cssEscape(instanceId)}"]`,
    )?.files?.[0];
    if ((task?.foto_verplicht || task?.fotoRequired) && !file) {
      this._notify("Voeg eerst een foto toe bij deze taak.", true);
      return;
    }
    this._busy.add(`task:${instanceId}`);
    this._render();
    try {
      let fotoUrl = task?.foto_url || null;
      if (file) fotoUrl = await this._uploadPhoto(file, instanceId);
      await this._hass.callService("familypoints", "taak_afmelden", {
        instance_id: instanceId,
        ...(fotoUrl ? { foto_url: fotoUrl } : {}),
      });
      this._notify("Taak afgemeld.");
    } catch (error) {
      this._notify(
        error?.body?.message || error?.message || "Taak kon niet worden afgemeld.",
        true,
      );
    } finally {
      this._busy.delete(`task:${instanceId}`);
      this._render();
    }
  }

  async _uploadPhoto(file, instanceId) {
    if (!file || !file.type?.startsWith("image/")) {
      throw new Error("Kies een geldige afbeelding.");
    }
    const fetchWithAuth = this._hass?.fetchWithAuth;
    if (typeof fetchWithAuth !== "function") {
      throw new Error("Foto-upload is niet beschikbaar in deze Home Assistant-sessie.");
    }
    const body = new FormData();
    body.append("file", file);
    body.append("instance_id", instanceId);
    const response = await fetchWithAuth("/api/familypoints/upload", {
      method: "POST",
      body,
    });
    if (!response?.ok) throw new Error("Foto-upload mislukt.");
    const result = await response.json();
    if (!result?.foto_url) throw new Error("Upload gaf geen foto-URL terug.");
    return result.foto_url;
  }

  _notify(message, error = false) {
    this._toast = message;
    this._render();
    window.clearTimeout?.(this._toastTimer);
    this._toastTimer = window.setTimeout(() => {
      this._toast = "";
      this._render();
    }, error ? 4000 : 2400);
  }

  _number(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  }

  _escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  _attr(value) {
    return this._escape(value);
  }

  _cssEscape(value) {
    if (window.CSS?.escape) return window.CSS.escape(String(value));
    return String(value).replaceAll("\\", "\\\\").replaceAll('"', '\\\\"');
  }

  _styles() {
    return `
      :host {
        display: block;
        color: var(--primary-text-color);
        font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif);
      }
      * { box-sizing: border-box; }
      ha-card {
        display: block;
        overflow: hidden;
        border-radius: 16px;
        background: var(--ha-card-background, var(--card-background-color));
        box-shadow: var(--ha-card-box-shadow, 0 2px 12px rgba(0,0,0,.08));
      }
      header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 14px 14px 10px;
      }
      .eyebrow {
        display: block;
        color: var(--secondary-text-color);
        font-size: .68rem;
        font-weight: 800;
        letter-spacing: .08em;
        text-transform: uppercase;
      }
      h2 { margin: 2px 0 0; font-size: 1.15rem; }
      h3 { margin: 0; font-size: .95rem; }
      p { margin: 3px 0 0; color: var(--secondary-text-color); font-size: .82rem; line-height: 1.35; }
      .count {
        min-width: 28px;
        height: 28px;
        display: grid;
        place-items: center;
        border-radius: 999px;
        color: white;
        background: var(--primary-color, #3b82f6);
        font-weight: 800;
      }
      .tasks { display: grid; gap: 8px; padding: 0 10px 10px; }
      .task {
        display: grid;
        grid-template-columns: 40px minmax(0, 1fr) auto auto;
        align-items: center;
        gap: 8px;
        min-height: 62px;
        padding: 8px;
        border: 1px solid var(--divider-color);
        border-radius: 13px;
      }
      .task.waiting { grid-template-columns: 40px minmax(0, 1fr); }
      .icon {
        width: 40px;
        height: 40px;
        display: grid;
        place-items: center;
        border-radius: 11px;
        color: var(--primary-color, #3b82f6);
        background: color-mix(in srgb, var(--primary-color, #3b82f6) 12%, transparent);
      }
      .task.waiting .icon { color: #d97706; background: color-mix(in srgb, #d97706 12%, transparent); }
      .copy { min-width: 0; }
      .status {
        display: flex;
        align-items: center;
        gap: 4px;
        margin-top: 3px;
        color: #d97706;
        font-size: .78rem;
        font-weight: 700;
      }
      .points {
        grid-column: 2 / -1;
        justify-self: end;
        color: #d97706;
        font-size: .72rem;
      }
      button, .camera {
        min-height: 42px;
        border: 0;
        border-radius: 10px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 5px;
        font: inherit;
        font-weight: 800;
      }
      button {
        padding: 8px 10px;
        color: white;
        background: #16a34a;
        cursor: pointer;
      }
      button:disabled { cursor: not-allowed; opacity: .48; }
      .camera {
        width: 42px;
        color: var(--primary-text-color);
        border: 1px dashed var(--divider-color);
        cursor: pointer;
      }
      .camera.selected { color: #16a34a; border-style: solid; border-color: #16a34a; }
      .camera input {
        position: absolute;
        width: 1px;
        height: 1px;
        opacity: 0;
        pointer-events: none;
      }
      .empty {
        min-height: 90px;
        display: grid;
        place-content: center;
        justify-items: center;
        gap: 6px;
        color: var(--secondary-text-color);
        font-weight: 700;
      }
      .remaining {
        padding: 0 14px 12px;
        text-align: center;
        color: var(--secondary-text-color);
        font-size: .78rem;
      }
      .toast {
        position: absolute;
        z-index: 20;
        left: 50%;
        bottom: 10px;
        max-width: calc(100% - 20px);
        padding: 8px 12px;
        border-radius: 10px;
        color: white;
        background: #202124;
        opacity: 0;
        transform: translate(-50%, 8px);
        pointer-events: none;
        transition: .2s ease;
        font-size: .82rem;
        text-align: center;
      }
      .toast.show { opacity: 1; transform: translate(-50%, 0); }
      @media (max-width: 420px) {
        .task { grid-template-columns: 36px minmax(0, 1fr) 42px auto; }
        .task.waiting { grid-template-columns: 36px minmax(0, 1fr); }
        .icon { width: 36px; height: 36px; }
        button { padding: 8px; }
      }
    `;
  }
}

if (!customElements.get("familypoints-card")) {
  customElements.define("familypoints-card", FamilyPointsCard);
}

if (!customElements.get("familypoints-tasks-card")) {
  customElements.define("familypoints-tasks-card", FamilyPointsTasksCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "familypoints-card")) {
  window.customCards.push({
    type: "familypoints-card",
    name: "FamilyPoints",
    description: "Gezinstaken, punten, beloningen, boodschappen en ranglijsten",
    preview: true,
  });
}
if (!window.customCards.some((card) => card.type === "familypoints-tasks-card")) {
  window.customCards.push({
    type: "familypoints-tasks-card",
    name: "FamilyPoints actieve taken",
    description: "Actieve en wachtende taken voor het huidige gezinslid",
    preview: true,
  });
}
