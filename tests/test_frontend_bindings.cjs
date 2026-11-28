const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class FakeShadowRoot {
  constructor() {
    this.activeElement = null;
    this.listeners = new Map();
  }

  addEventListener(type, callback) {
    const listeners = this.listeners.get(type) || [];
    listeners.push(callback);
    this.listeners.set(type, listeners);
  }
}

class FakeHTMLElement {
  constructor() {
    this.shadowRoot = new FakeShadowRoot();
  }

  attachShadow() {
    return this.shadowRoot;
  }
}

const Cards = {};
const context = {
  HTMLElement: FakeHTMLElement,
  customElements: {
    get: () => undefined,
    define: (_name, constructor) => {
      Cards[_name] = constructor;
    },
  },
  window: {
    customCards: [],
    setTimeout: (callback) => callback(),
    clearTimeout: () => {},
  },
  fetch: async () => {},
  FormData,
  console,
};
vm.createContext(context);
const frontendSource = fs.readFileSync(
  "custom_components/familypoints/www/familypoints-card.js",
  "utf8",
);
vm.runInContext(frontendSource, context);
assert.match(
  frontendSource,
  /<button type="button" class="primary" data-action="save-template">/,
  "task save must bypass native form submission",
);

const card = new Cards["familypoints-card"]();
card._hass = {
  connection: {
    subscribeEvents: () => {
      card._subscribeCalls += 1;
      return () => {};
    },
  },
  states: {},
  user: { id: "parent", is_admin: false },
};
card._subscribeCalls = 0;
card._renderSafely = () => {
  if (!card._bound) card._bind();
};
card._subscribe = () => {};

card.connectedCallback();
card.disconnectedCallback();
card.connectedCallback();

for (const eventName of ["click", "submit", "change"]) {
  assert.equal(
    card.shadowRoot.listeners.get(eventName).length,
    1,
    `${eventName} listener was registered more than once after reconnect`,
  );
}

assert.equal(card._subscribeCalls, 0);

card._hass.states = {
  "sensor.familypoints_full": {
    entity_id: "sensor.familypoints_full",
    attributes: {
      familypoints_data: {
        task_instances: [
          {
            instance_id: "task-1",
            titel: "Vuilnis",
            status: "wacht_op_goedkeuring",
            toegewezen_user_ids: ["olivier"],
            uitgevoerd_door_user_id: "olivier",
          },
        ],
      },
    },
  },
  "sensor.familypoints_pending": {
    entity_id: "sensor.familypoints_pending",
    attributes: {
      taken: [
        {
          instance_id: "task-1",
          titel: "Vuilnis",
          uitgevoerd_door_user_id: "olivier",
        },
      ],
    },
  },
};
const mergedTask = card._readData().task_instances[0];
assert.equal(
  mergedTask.status,
  "wacht_op_goedkeuring",
  "compact approval attributes must not overwrite complete task data",
);
assert.deepEqual(mergedTask.toegewezen_user_ids, ["olivier"]);

const completedCard = new Cards["familypoints-card"]();
completedCard._hass = { user: { id: "parent", is_admin: true }, config: { time_zone: "Europe/Amsterdam" } };
completedCard._data = {
  members: [{ ha_user_id: "child", weergavenaam: "Kind" }],
  task_instances: [
    { instance_id: "done", titel: "Vuilnis", status: "goedgekeurd", afgemeld_op: new Date().toISOString(), uitgevoerd_door_user_id: "child", punten: 5 },
    { instance_id: "old", titel: "Gisteren", status: "goedgekeurd", afgemeld_op: "2020-01-01T10:00:00Z" },
    { instance_id: "pending", titel: "Wacht", status: "wacht_op_goedkeuring", afgemeld_op: new Date().toISOString() },
  ],
};
const completedHtml = completedCard._renderCompletedToday();
assert.match(completedHtml, /Vuilnis/);
assert.match(completedHtml, /Kind/);
assert.match(completedHtml, /data-action="reactivate-task" data-id="done"/);
assert.doesNotMatch(completedHtml, /Gisteren|Wacht/);

const picnicCard = new Cards["familypoints-card"]();
picnicCard.setConfig({ picnic_entity: "todo.picnicwen_winkelwagen" });
picnicCard._hass = {
  user: { id: "parent" },
  states: { "todo.picnicwen_winkelwagen": { state: "2" } },
};
picnicCard._data = { members: [{ ha_user_id: "parent", rol: "ouder" }] };
picnicCard._todoItems = [{ uid: "item-1", summary: "Melk", status: "needs_action" }];
assert.match(picnicCard._renderTodo(), /data-action="send-to-picnic" data-id="item-1"/);
picnicCard._data.members[0].rol = "kind";
assert.doesNotMatch(picnicCard._renderTodo(), /data-action="send-to-picnic"/);

const stableCard = new Cards["familypoints-card"]();
stableCard._refreshTodo = () => {};
let renders = 0;
stableCard._renderSafely = () => { renders += 1; };
stableCard.hass = { user: { id: "parent", is_admin: true }, states: {} };
stableCard.hass = { user: { id: "parent", is_admin: true }, states: {} };
assert.equal(renders, 1, "unrelated HA updates must not replace the card");
stableCard.hass = { user: { id: "child", is_admin: false }, states: {} };
assert.equal(renders, 2, "changing the logged-in user must refresh the card");

const editingCard = new Cards["familypoints-card"]();
editingCard._hass = { user: { id: "parent" }, states: {} };
editingCard._data = {
  members: [{ ha_user_id: "parent", rol: "ouder" }],
  task_instances: [],
  task_templates: [],
  rewards: [],
  reward_claims: [],
  ledger: [],
};
editingCard._tab = "beheer";
editingCard._adminTab = "inhoud";
editingCard._bound = true;
editingCard._editingTemplate = true;
editingCard.shadowRoot.querySelector = () => null;
let draftTitle = "Niet-opgeslagen taak";
Object.defineProperty(editingCard.shadowRoot, "innerHTML", {
  set() {
    draftTitle = "";
  },
});
editingCard._renderSafely();
assert.equal(
  draftTitle,
  "Niet-opgeslagen taak",
  "an unfocused task editor must retain its draft during HA updates",
);

const TasksCard = Cards["familypoints-tasks-card"];
assert.equal(typeof TasksCard, "function", "active tasks card must be registered");

const tasksCard = new TasksCard();
tasksCard.setConfig({ title: "Mijn taken", max_items: 3 });
tasksCard._hass = {
  user: { id: "olivier" },
  states: {
    "sensor.familypoints_full": {
      entity_id: "sensor.familypoints_full",
      attributes: {
        familypoints_data: {
          task_instances: [
            {
              instance_id: "open-1",
              titel: "Kamervloer vegen",
              status: "open",
              toegewezen_user_ids: ["olivier"],
            },
            {
              instance_id: "waiting-1",
              titel: "Afval wegbrengen",
              status: "wacht_op_goedkeuring",
              toegewezen_user_ids: ["olivier"],
            },
            {
              instance_id: "other-1",
              titel: "Boodschappen halen",
              status: "open",
              toegewezen_user_ids: ["anders"],
            },
          ],
        },
      },
    },
  },
};

assert.deepEqual(
  JSON.parse(JSON.stringify(tasksCard._activeTasks().map((task) => task.instance_id))),
  ["open-1", "waiting-1"],
  "active tasks card must show only tasks visible to the current member",
);

tasksCard._render();
assert.match(
  tasksCard.shadowRoot.innerHTML,
  /Kamervloer vegen/,
  "active tasks card must render task titles",
);
