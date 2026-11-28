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

let Card;
const context = {
  HTMLElement: FakeHTMLElement,
  customElements: {
    get: () => undefined,
    define: (_name, constructor) => {
      Card = constructor;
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

const card = new Card();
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
