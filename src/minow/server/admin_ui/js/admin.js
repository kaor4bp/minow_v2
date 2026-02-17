const API = '/minow/admin';
const byId = (id) => document.getElementById(id);

const EMPTY_SCHEMA = {
    schema_version: 3,
    settings: {},
    datasets: {},
    state_machines: {},
    mutators: {},
    actions_catalog: {},
    routes: [],
    listen_taps: [],
};

function clone(value) {
    return JSON.parse(JSON.stringify(value));
}

function writeOut(id, value) {
    byId(id).textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

function escapeHtml(value) {
    return String(value)
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        .replaceAll("'", '&#39;');
}

function shortTime(iso) {
    if (!iso) return '-';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString();
}

async function call(path, init = {}) {
    const headers = {...(init.headers || {})};
    if (!('content-type' in headers) && !('Content-Type' in headers)) {
        headers['content-type'] = 'application/json';
    }
    const resp = await fetch(`${API}${path}`, {...init, headers});
    const text = await resp.text();
    let payload;
    try {
        payload = text ? JSON.parse(text) : {};
    } catch {
        payload = text;
    }
    if (!resp.ok) {
        throw new Error(typeof payload === 'string' ? payload : JSON.stringify(payload));
    }
    return payload;
}

function parseJson(raw, label, fallback = null) {
    const trimmed = String(raw || '').trim();
    if (!trimmed && fallback !== null) return fallback;
    try {
        return JSON.parse(trimmed);
    } catch (err) {
        throw new Error(`${label}: invalid JSON: ${err.message}`);
    }
}

function parseMaybeJsonOrString(raw) {
    const trimmed = String(raw || '').trim();
    if (!trimmed) return null;
    try {
        return JSON.parse(trimmed);
    } catch {
        return trimmed;
    }
}

function parseMethods(raw) {
    const methods = String(raw || '')
        .split(',')
        .map((item) => item.trim().toUpperCase())
        .filter(Boolean);
    if (methods.length === 0) return null;
    if (methods.length === 1) return methods[0];
    return methods;
}

function parseScalar(raw) {
    const value = String(raw || '').trim();
    if (!value) return '';
    if (value === 'true') return true;
    if (value === 'false') return false;
    if (/^-?\d+$/.test(value)) return Number(value);
    if (/^-?\d+\.\d+$/.test(value)) return Number(value);
    return value;
}

function normalizeSchema(payload) {
    const schema = {...clone(EMPTY_SCHEMA), ...(payload || {})};
    schema.settings = schema.settings || {};
    schema.datasets = schema.datasets || {};
    schema.state_machines = schema.state_machines || {};
    schema.mutators = schema.mutators || {};
    schema.actions_catalog = schema.actions_catalog || {};
    schema.routes = Array.isArray(schema.routes) ? schema.routes : [];
    schema.listen_taps = Array.isArray(schema.listen_taps) ? schema.listen_taps : [];
    return schema;
}

function readSchemaBuffer() {
    const schema = parseJson(byId('schema-json').value, 'schema-json', clone(EMPTY_SCHEMA));
    return normalizeSchema(schema);
}

function writeSchemaBuffer(schema) {
    const normalized = normalizeSchema(schema);
    byId('schema-json').value = JSON.stringify(normalized, null, 2);
    refreshDatalistsFromSchema(normalized);
    byId('schema-routes-count').value = `${normalized.routes.length} / ${normalized.listen_taps.length}`;
}

function setDatalistOptions(id, values) {
    byId(id).innerHTML = values.map((v) => `<option value="${escapeHtml(v)}"></option>`).join('');
}

function refreshDatalistsFromSchema(schema) {
    setDatalistOptions('actions-catalog-list', Object.keys(schema.actions_catalog || {}).sort());
    setDatalistOptions('dataset-list', Object.keys(schema.datasets || {}).sort());
    setDatalistOptions('mutator-list', Object.keys(schema.mutators || {}).sort());
    setDatalistOptions('machine-list', Object.keys(schema.state_machines || {}).sort());
    byId('datasets-count-value').textContent = `${Object.keys(schema.datasets || {}).length}`;
    byId('actions-count-value').textContent = `${Object.keys(schema.actions_catalog || {}).length}`;
}

function matcherRowTemplate(kindLabel) {
    const wrap = document.createElement('div');
    wrap.className = 'row-card matcher-row';
    wrap.innerHTML = `
        <div class="row-head"><span class="title">${kindLabel}</span><button type="button" class="warn remove-row">Удалить</button></div>
        <div class="grid-4">
          <div><label>key</label><input type="text" class="matcher-key" placeholder="x-tenant" /></div>
          <div>
            <label>operator</label>
            <select class="matcher-op">
              <option value="exact">exact</option>
              <option value="eq">eq</option>
              <option value="ne">ne</option>
              <option value="gt">gt</option>
              <option value="gte">gte</option>
              <option value="lt">lt</option>
              <option value="lte">lte</option>
              <option value="in">in</option>
              <option value="not_in">not_in</option>
              <option value="contains">contains</option>
              <option value="regex">regex</option>
              <option value="exists">exists</option>
              <option value="not_exists">not_exists</option>
            </select>
          </div>
          <div><label>value</label><input type="text" class="matcher-value" placeholder="qa | [200,201]" /></div>
          <div><label>bind</label><input type="text" class="matcher-bind" placeholder="tenant" /></div>
        </div>
      `;
    wrap.querySelector('.remove-row').onclick = () => wrap.remove();
    return wrap;
}

function variableRowTemplate() {
    const wrap = document.createElement('div');
    wrap.className = 'row-card variable-row';
    wrap.innerHTML = `
        <div class="row-head"><span class="title">Variable</span><button type="button" class="warn remove-row">Удалить</button></div>
        <div class="grid-4">
          <div><label>var</label><input type="text" class="var-name" placeholder="product_ids" /></div>
          <div>
            <label>cast</label>
            <select class="var-cast">
              <option value="string">string</option>
              <option value="int">int</option>
              <option value="float">float</option>
              <option value="bool">bool</option>
              <option value="list" selected>list</option>
            </select>
          </div>
          <div><label>separator</label><input type="text" class="var-separator" value="," /></div>
          <div>
            <label>item_cast</label>
            <select class="var-item-cast">
              <option value="string" selected>string</option>
              <option value="int">int</option>
              <option value="float">float</option>
              <option value="bool">bool</option>
            </select>
          </div>
        </div>
        <div class="grid-3" style="margin-top:6px;">
          <div>
            <label>on_error</label>
            <select class="var-on-error">
              <option value="fail_rule">fail_rule</option>
              <option value="use_default">use_default</option>
            </select>
          </div>
          <div style="grid-column: span 2;">
            <label>default (JSON)</label>
            <textarea class="var-default" style="min-height:54px;">[]</textarea>
          </div>
        </div>
      `;
    wrap.querySelector('.remove-row').onclick = () => wrap.remove();
    return wrap;
}

function datasetKeyRowTemplate() {
    const row = document.createElement('div');
    row.className = 'row-card dataset-key-row';
    row.innerHTML = `
        <div class="grid-4">
          <div><label>key field</label><input type="text" class="dataset-key-name" placeholder="tenant" /></div>
          <div style="grid-column: span 2;"><label>value/template</label><input type="text" class="dataset-key-value" placeholder="{tenant}" /></div>
          <div style="display:flex; align-items:flex-end;"><button type="button" class="warn remove-row" style="width:100%;">Удалить</button></div>
        </div>
      `;
    row.querySelector('.remove-row').onclick = () => row.remove();
    return row;
}

function datasetManyRowTemplate() {
    const row = document.createElement('div');
    row.className = 'row-card dataset-many-row';
    row.innerHTML = `
        <div class="row-head"><span class="title">Bulk key map (JSON object)</span><button type="button" class="warn remove-row">Удалить</button></div>
        <textarea class="dataset-many-json" style="min-height:66px;">{"tenant":"{tenant}","order_id":"{order_id}"}</textarea>
      `;
    row.querySelector('.remove-row').onclick = () => row.remove();
    return row;
}


function parseCsvList(raw) {
    return String(raw || '').split(',').map((item) => item.trim()).filter(Boolean);
}


function actionRowTemplate(index) {
    const wrap = document.createElement('div');
    wrap.className = 'row-card action-row';
    wrap.dataset.actionIndex = String(index);
    wrap.innerHTML = `
        <div class="row-head">
          <span class="title">Action #${index}</span>
          <button type="button" class="warn remove-action">Удалить action</button>
        </div>

        <div class="grid-4">
          <div>
            <label>source</label>
            <select class="action-source">
              <option value="inline" selected>inline</option>
              <option value="ref">ref (actions_catalog id)</option>
            </select>
          </div>
          <div class="action-ref-wrap" style="display:none;">
            <label>action ref</label>
            <input type="text" class="action-ref" list="actions-catalog-list" placeholder="proxy_primary" />
          </div>
          <div class="action-inline-wrap">
            <label>action.id (optional)</label>
            <input type="text" class="action-id" placeholder="proxy_primary" />
          </div>
          <div class="action-inline-wrap">
            <label>do</label>
            <select class="action-do">
              <option value="PROXY">PROXY</option>
              <option value="MOCK">MOCK</option>
              <option value="REDIRECT">REDIRECT</option>
            </select>
          </div>
        </div>

        <div class="action-inline-wrap">
          <div class="section action-proxy">
            <div class="section-title">PROXY</div>
            <div class="grid-4">
              <div>
                <label>patch_cors</label>
                <select class="proxy-patch-cors">
                  <option value="false" selected>false</option>
                  <option value="true">true</option>
                </select>
              </div>
              <div></div>
              <div></div>
              <div></div>
            </div>

            <div class="section mutator-block request-mutator-block">
              <div class="section-title">request_modify</div>
              <div class="grid-3">
                <div>
                  <label>mutator source</label>
                  <select class="mutator-source">
                    <option value="none" selected>none</option>
                    <option value="ref">ref</option>
                    <option value="inline">inline</option>
                  </select>
                </div>
                <div class="mutator-ref-wrap" style="display:none;">
                  <label>mutator ref</label>
                  <input type="text" class="mutator-ref" list="mutator-list" placeholder="req_proxy_orders" />
                </div>
                <div></div>
              </div>
              <div class="mutator-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline mutator JSON</label>
                <textarea class="mutator-inline-json" style="min-height:72px;">{"set_headers":{"x-source":"minow"}}</textarea>
              </div>
            </div>

            <div class="section">
              <div class="section-title">response_match</div>
              <div class="grid-4">
                <div>
                  <label>status mode</label>
                  <select class="resp-status-mode">
                    <option value="none" selected>none</option>
                    <option value="eq">eq</option>
                    <option value="range">gte/lte</option>
                    <option value="in">in</option>
                  </select>
                </div>
                <div><label>status A</label><input type="text" class="resp-status-a" placeholder="200" /></div>
                <div><label>status B</label><input type="text" class="resp-status-b" placeholder="299" /></div>
                <div><label>status list (CSV)</label><input type="text" class="resp-status-list" placeholder="200,201" /></div>
              </div>
              <label style="margin-top:6px;">response_match extra JSON (optional merge)</label>
              <textarea class="resp-match-extra" style="min-height:64px;" placeholder='{"headers":[{"key":"x-upstream","exists":true}]}'></textarea>
            </div>

            <div class="section mutator-block response-mutator-block">
              <div class="section-title">response_modify</div>
              <div class="grid-3">
                <div>
                  <label>mutator source</label>
                  <select class="mutator-source">
                    <option value="none" selected>none</option>
                    <option value="ref">ref</option>
                    <option value="inline">inline</option>
                  </select>
                </div>
                <div class="mutator-ref-wrap" style="display:none;">
                  <label>mutator ref</label>
                  <input type="text" class="mutator-ref" list="mutator-list" placeholder="resp_proxy_orders" />
                </div>
                <div></div>
              </div>
              <div class="mutator-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline mutator JSON</label>
                <textarea class="mutator-inline-json" style="min-height:72px;">{"set_headers":{"x-proxy":"1"}}</textarea>
              </div>
            </div>

            <div class="section handler-timeout">
              <div class="section-title">on_timeout</div>
              <div class="grid-3">
                <div>
                  <label>handler mode</label>
                  <select class="handler-mode">
                    <option value="none" selected>none</option>
                    <option value="action_id">action_id</option>
                    <option value="skip">skip</option>
                    <option value="drop_request">drop_request</option>
                    <option value="inline_action">inline_action_json</option>
                  </select>
                </div>
                <div class="handler-event-wrap" style="display:none;">
                  <label>action id</label>
                  <input type="text" class="handler-event-id" placeholder="mock_timeout" />
                </div>
                <div></div>
              </div>
              <div class="handler-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline action JSON</label>
                <textarea class="handler-inline-json" style="min-height:70px;">{"do":"MOCK","response":{"status_code":504,"json":{"error":"timeout"}}}</textarea>
              </div>
            </div>

            <div class="section handler-tls">
              <div class="section-title">on_tls_error</div>
              <div class="grid-3">
                <div>
                  <label>handler mode</label>
                  <select class="handler-mode">
                    <option value="none" selected>none</option>
                    <option value="action_id">action_id</option>
                    <option value="skip">skip</option>
                    <option value="drop_request">drop_request</option>
                    <option value="inline_action">inline_action_json</option>
                  </select>
                </div>
                <div class="handler-event-wrap" style="display:none;">
                  <label>action id</label>
                  <input type="text" class="handler-event-id" placeholder="mock_tls" />
                </div>
                <div></div>
              </div>
              <div class="handler-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline action JSON</label>
                <textarea class="handler-inline-json" style="min-height:70px;">{"do":"MOCK","response":{"status_code":525,"json":{"error":"tls"}}}</textarea>
              </div>
            </div>

            <div class="section handler-network">
              <div class="section-title">on_network_error</div>
              <div class="grid-3">
                <div>
                  <label>handler mode</label>
                  <select class="handler-mode">
                    <option value="none" selected>none</option>
                    <option value="action_id">action_id</option>
                    <option value="skip">skip</option>
                    <option value="drop_request">drop_request</option>
                    <option value="inline_action">inline_action_json</option>
                  </select>
                </div>
                <div class="handler-event-wrap" style="display:none;">
                  <label>action id</label>
                  <input type="text" class="handler-event-id" placeholder="mock_network" />
                </div>
                <div></div>
              </div>
              <div class="handler-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline action JSON</label>
                <textarea class="handler-inline-json" style="min-height:70px;">{"do":"MOCK","response":{"status_code":502,"json":{"error":"network"}}}</textarea>
              </div>
            </div>

            <div class="section handler-disconnect">
              <div class="section-title">on_disconnect</div>
              <div class="grid-3">
                <div>
                  <label>handler mode</label>
                  <select class="handler-mode">
                    <option value="none" selected>none</option>
                    <option value="action_id">action_id</option>
                    <option value="skip">skip</option>
                    <option value="drop_request">drop_request</option>
                    <option value="inline_action">inline_action_json</option>
                  </select>
                </div>
                <div class="handler-event-wrap" style="display:none;">
                  <label>action id</label>
                  <input type="text" class="handler-event-id" placeholder="mock_disconnect" />
                </div>
                <div></div>
              </div>
              <div class="handler-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline action JSON</label>
                <textarea class="handler-inline-json" style="min-height:70px;">{"do":"MOCK","response":{"status_code":499,"json":{"error":"disconnect"}}}</textarea>
              </div>
            </div>
          </div>

          <div class="section action-mock" style="display:none;">
            <div class="section-title">MOCK</div>

            <div class="section dataset-block">
              <div class="grid-4">
                <div>
                  <label>use dataset</label>
                  <select class="dataset-enabled">
                    <option value="false" selected>false</option>
                    <option value="true">true</option>
                  </select>
                </div>
                <div>
                  <label>result_shape</label>
                  <select class="dataset-result-shape">
                    <option value="flat" selected>flat</option>
                    <option value="grouped">grouped</option>
                  </select>
                </div>
                <div>
                  <label>source mode</label>
                  <select class="dataset-source-mode">
                    <option value="ref" selected>ref</option>
                    <option value="inline">inline DatasetSpec</option>
                  </select>
                </div>
                <div>
                  <label>lookup.mode</label>
                  <select class="dataset-lookup-mode">
                    <option value="one" selected>one</option>
                    <option value="many">many</option>
                  </select>
                </div>
              </div>

              <div class="dataset-enabled-wrap" style="display:none; margin-top:6px;">
                <div class="dataset-source-ref-wrap">
                  <label>dataset source id</label>
                  <input type="text" class="dataset-source-ref" list="dataset-list" placeholder="http_responses" />
                </div>
                <div class="dataset-source-inline-wrap" style="display:none; margin-top:6px;">
                  <label>inline DatasetSpec JSON</label>
                  <textarea class="dataset-source-inline-json" style="min-height:60px;">{"key_field":"composite","value_kind":"http_response"}</textarea>
                </div>

                <div class="grid-4" style="margin-top:6px;">
                  <div>
                    <label>on_not_exists</label>
                    <select class="dataset-on-not-exists">
                      <option value="skip_step" selected>skip_step</option>
                      <option value="fail_step">fail_step</option>
                    </select>
                  </div>
                  <div>
                    <label>not_found_scope</label>
                    <select class="dataset-not-found-scope">
                      <option value="all" selected>all</option>
                      <option value="any">any</option>
                    </select>
                  </div>
                  <div>
                    <label>allow_many_per_key</label>
                    <select class="dataset-allow-many">
                      <option value="false" selected>false</option>
                      <option value="true">true</option>
                    </select>
                  </div>
                  <div></div>
                </div>

                <div class="section dataset-one-wrap" style="margin-top:6px;">
                  <div class="section-title">lookup.key (mode=one)</div>
                  <div class="dataset-keys-list row-list"></div>
                  <div class="btn-row"><button type="button" class="secondary add-dataset-key">+ key field</button></div>
                </div>

                <div class="section dataset-many-wrap" style="display:none; margin-top:6px;">
                  <div class="section-title">lookup.keys (mode=many)</div>
                  <div class="dataset-many-list row-list"></div>
                  <div class="btn-row"><button type="button" class="secondary add-dataset-many-key">+ key map</button></div>
                </div>
              </div>
            </div>

            <div class="section mock-response-block">
              <div class="section-title">response</div>
              <div class="grid-3">
                <div><label>status_code</label><input type="text" class="resp-status" value="200" /></div>
                <div><label>headers (JSON or template string)</label><input type="text" class="resp-headers" placeholder='{"content-type":"application/json"} | {dataset.headers}' /></div>
                <div>
                  <label>body kind</label>
                  <select class="resp-body-kind">
                    <option value="json" selected>json</option>
                    <option value="text">text</option>
                    <option value="body">body</option>
                    <option value="body_base64">body_base64</option>
                    <option value="none">none</option>
                  </select>
                </div>
              </div>
              <label style="margin-top:6px;">body payload (JSON/string/template)</label>
              <textarea class="resp-body" style="min-height:70px;">{"ok":true}</textarea>
            </div>

            <div class="section mutator-block response-mutator-block">
              <div class="section-title">response_modify</div>
              <div class="grid-3">
                <div>
                  <label>mutator source</label>
                  <select class="mutator-source">
                    <option value="none" selected>none</option>
                    <option value="ref">ref</option>
                    <option value="inline">inline</option>
                  </select>
                </div>
                <div class="mutator-ref-wrap" style="display:none;">
                  <label>mutator ref</label>
                  <input type="text" class="mutator-ref" list="mutator-list" placeholder="resp_orders" />
                </div>
                <div></div>
              </div>
              <div class="mutator-inline-wrap" style="display:none; margin-top:6px;">
                <label>inline mutator JSON</label>
                <textarea class="mutator-inline-json" style="min-height:72px;">{"set_headers":{"x-source":"mock"}}</textarea>
              </div>
            </div>
          </div>

          <div class="section action-redirect" style="display:none;">
            <div class="section-title">REDIRECT</div>
            <div class="grid-2">
              <div><label>status_code</label><input type="number" class="redirect-status" min="300" max="399" value="307" /></div>
              <div><label>url</label><input type="text" class="redirect-url" placeholder="https://new.example.internal/v2/users/{user_id}" /></div>
            </div>
          </div>

          <div class="section state-block">
            <div class="section-title">state (optional)</div>
            <div class="grid-4">
              <div>
                <label>enable state</label>
                <select class="state-enabled">
                  <option value="false" selected>false</option>
                  <option value="true">true</option>
                </select>
              </div>
              <div>
                <label>machine source</label>
                <select class="state-machine-source">
                  <option value="ref" selected>ref</option>
                  <option value="inline">inline StateMachineSpec</option>
                </select>
              </div>
              <div class="state-machine-ref-wrap">
                <label>machine id</label>
                <input type="text" class="state-machine-ref" list="machine-list" placeholder="checkout" />
              </div>
              <div></div>
            </div>
            <div class="state-enabled-wrap" style="display:none; margin-top:6px;">
              <div class="state-machine-inline-wrap" style="display:none;">
                <label>inline machine JSON</label>
                <textarea class="state-machine-inline-json" style="min-height:70px;">{"initial":"STARTED","phases":{"STARTED":{"on":{"selected":"IN_FLIGHT","success":"DONE","failure":"FAILED"}},"IN_FLIGHT":{"on":{"success":"DONE","failure":"FAILED"}},"DONE":{"on":{"selected":"DONE"}},"FAILED":{"on":{"selected":"FAILED"}}}}</textarea>
              </div>
              <div class="grid-4" style="margin-top:6px;">
                <div><label>allow_phases (CSV)</label><input type="text" class="state-allow-phases" placeholder="STARTED,RETRY_ALLOWED" /></div>
                <div><label>lock.wait_timeout_ms</label><input type="number" class="state-lock-wait" min="1" placeholder="1500" /></div>
                <div><label>lock.lease_ms</label><input type="number" class="state-lock-lease" min="1" placeholder="5000" /></div>
                <div><label>lock.poll_interval_ms</label><input type="number" class="state-lock-poll" min="1" placeholder="25" /></div>
              </div>
              <label style="margin-top:6px;">phase_overrides JSON (optional)</label>
              <textarea class="state-phase-overrides" style="min-height:58px;" placeholder='{"STARTED":{"timeout":"UPSTREAM_TIMEOUT"}}'></textarea>
            </div>
          </div>
        </div>
      `;

    wrap.querySelector('.remove-action').onclick = () => wrap.remove();
    wireActionRow(wrap);
    return wrap;
}

function updateMutatorBlock(block) {
    const source = block.querySelector('.mutator-source').value;
    block.querySelector('.mutator-ref-wrap').style.display = source === 'ref' ? 'block' : 'none';
    block.querySelector('.mutator-inline-wrap').style.display = source === 'inline' ? 'block' : 'none';
}

function updateHandlerBlock(block) {
    const mode = block.querySelector('.handler-mode').value;
    block.querySelector('.handler-event-wrap').style.display = mode === 'action_id' ? 'block' : 'none';
    block.querySelector('.handler-inline-wrap').style.display = mode === 'inline_action' ? 'block' : 'none';
}

function updateDatasetBlock(actionRow) {
    const mockBlock = actionRow.querySelector('.action-mock');
    const enabled = mockBlock.querySelector('.dataset-enabled').value === 'true';
    const enabledWrap = mockBlock.querySelector('.dataset-enabled-wrap');
    enabledWrap.style.display = enabled ? 'block' : 'none';
    if (!enabled) return;

    const sourceMode = mockBlock.querySelector('.dataset-source-mode').value;
    mockBlock.querySelector('.dataset-source-ref-wrap').style.display = sourceMode === 'ref' ? 'block' : 'none';
    mockBlock.querySelector('.dataset-source-inline-wrap').style.display = sourceMode === 'inline' ? 'block' : 'none';

    const lookupMode = mockBlock.querySelector('.dataset-lookup-mode').value;
    mockBlock.querySelector('.dataset-one-wrap').style.display = lookupMode === 'one' ? 'block' : 'none';
    mockBlock.querySelector('.dataset-many-wrap').style.display = lookupMode === 'many' ? 'block' : 'none';
}

function updateStateBlock(actionRow) {
    const block = actionRow.querySelector('.state-block');
    const enabled = block.querySelector('.state-enabled').value === 'true';
    const enabledWrap = block.querySelector('.state-enabled-wrap');
    enabledWrap.style.display = enabled ? 'block' : 'none';
    if (!enabled) return;

    const source = block.querySelector('.state-machine-source').value;
    block.querySelector('.state-machine-ref-wrap').style.display = source === 'ref' ? 'block' : 'none';
    block.querySelector('.state-machine-inline-wrap').style.display = source === 'inline' ? 'block' : 'none';
}

function updateActionRow(actionRow) {
    const source = actionRow.querySelector('.action-source').value;
    actionRow.querySelector('.action-ref-wrap').style.display = source === 'ref' ? 'block' : 'none';
    actionRow.querySelectorAll('.action-inline-wrap').forEach((el) => {
        el.style.display = source === 'inline' ? 'block' : 'none';
    });
    if (source === 'ref') return;

    const actionDo = actionRow.querySelector('.action-do').value;
    actionRow.querySelector('.action-proxy').style.display = actionDo === 'PROXY' ? 'block' : 'none';
    actionRow.querySelector('.action-mock').style.display = actionDo === 'MOCK' ? 'block' : 'none';
    actionRow.querySelector('.action-redirect').style.display = actionDo === 'REDIRECT' ? 'block' : 'none';
    actionRow.querySelector('.state-block').style.display = actionDo === 'REDIRECT' ? 'none' : 'block';

    actionRow.querySelectorAll('.mutator-block').forEach(updateMutatorBlock);
    actionRow.querySelectorAll('.handler-timeout, .handler-tls, .handler-network, .handler-disconnect').forEach(updateHandlerBlock);
    updateDatasetBlock(actionRow);
    updateStateBlock(actionRow);
}

function wireActionRow(actionRow) {
    actionRow.querySelector('.action-source').onchange = () => updateActionRow(actionRow);
    actionRow.querySelector('.action-do').onchange = () => updateActionRow(actionRow);

    actionRow.querySelectorAll('.mutator-source').forEach((select) => {
        select.onchange = () => updateMutatorBlock(select.closest('.mutator-block'));
    });

    actionRow.querySelectorAll('.handler-mode').forEach((select) => {
        select.onchange = () => updateHandlerBlock(select.closest('.handler-timeout, .handler-tls, .handler-network, .handler-disconnect'));
    });

    const mockBlock = actionRow.querySelector('.action-mock');
    mockBlock.querySelector('.dataset-enabled').onchange = () => updateDatasetBlock(actionRow);
    mockBlock.querySelector('.dataset-source-mode').onchange = () => updateDatasetBlock(actionRow);
    mockBlock.querySelector('.dataset-lookup-mode').onchange = () => updateDatasetBlock(actionRow);
    mockBlock.querySelector('.add-dataset-key').onclick = () => {
        mockBlock.querySelector('.dataset-keys-list').appendChild(datasetKeyRowTemplate());
    };
    mockBlock.querySelector('.add-dataset-many-key').onclick = () => {
        mockBlock.querySelector('.dataset-many-list').appendChild(datasetManyRowTemplate());
    };

    const stateBlock = actionRow.querySelector('.state-block');
    stateBlock.querySelector('.state-enabled').onchange = () => updateStateBlock(actionRow);
    stateBlock.querySelector('.state-machine-source').onchange = () => updateStateBlock(actionRow);

    updateActionRow(actionRow);
}


function updateSchemaMutatorKindVisibility() {
    const isRequest = byId('schema-mutator-kind').value === 'request';
    byId('schema-mutator-request-fields').style.display = isRequest ? 'grid' : 'none';
    byId('schema-mutator-response-fields').style.display = isRequest ? 'none' : 'grid';
}


function setMutatorBindingIntoBlock(block, value) {
    if (!value) {
        block.querySelector('.mutator-source').value = 'none';
        updateMutatorBlock(block);
        return;
    }
    if (typeof value === 'string') {
        block.querySelector('.mutator-source').value = 'ref';
        block.querySelector('.mutator-ref').value = value;
        updateMutatorBlock(block);
        return;
    }
    block.querySelector('.mutator-source').value = 'inline';
    block.querySelector('.mutator-inline-json').value = JSON.stringify(value, null, 2);
    updateMutatorBlock(block);
}

function setHandlerBlockValue(block, handler) {
    const modeEl = block.querySelector('.handler-mode');
    const idEl = block.querySelector('.handler-event-id');
    const jsonEl = block.querySelector('.handler-inline-json');

    if (handler === null || handler === undefined) {
        modeEl.value = 'none';
    } else if (handler === 'skip') {
        modeEl.value = 'skip';
    } else if (handler === 'drop_request') {
        modeEl.value = 'drop_request';
    } else if (typeof handler === 'string') {
        modeEl.value = 'action_id';
        idEl.value = handler;
    } else if (typeof handler === 'object') {
        modeEl.value = 'inline_action';
        jsonEl.value = JSON.stringify(handler, null, 2);
    } else {
        modeEl.value = 'none';
    }
    updateHandlerBlock(block);
}

function setStateSpecIntoActionRow(actionRow, state) {
    const block = actionRow.querySelector('.state-block');
    if (!state || typeof state !== 'object') {
        block.querySelector('.state-enabled').value = 'false';
        updateStateBlock(actionRow);
        return;
    }
    block.querySelector('.state-enabled').value = 'true';
    const machine = state.machine;
    if (typeof machine === 'string') {
        block.querySelector('.state-machine-source').value = 'ref';
        block.querySelector('.state-machine-ref').value = machine;
    } else {
        block.querySelector('.state-machine-source').value = 'inline';
        block.querySelector('.state-machine-inline-json').value = JSON.stringify(machine || {}, null, 2);
    }
    block.querySelector('.state-allow-phases').value = Array.isArray(state.allow_phases) ? state.allow_phases.join(',') : '';
    const lock = state.lock || {};
    block.querySelector('.state-lock-wait').value = lock.wait_timeout_ms ?? '';
    block.querySelector('.state-lock-lease').value = lock.lease_ms ?? '';
    block.querySelector('.state-lock-poll').value = lock.poll_interval_ms ?? '';
    block.querySelector('.state-phase-overrides').value = state.phase_overrides ? JSON.stringify(state.phase_overrides, null, 2) : '';
    updateStateBlock(actionRow);
}

function setDatasetBindingIntoMockBlock(mockBlock, dataset) {
    if (!dataset || typeof dataset !== 'object') {
        mockBlock.querySelector('.dataset-enabled').value = 'false';
        const actionRow = mockBlock.closest('.action-row');
        if (actionRow) updateDatasetBlock(actionRow);
        return;
    }

    mockBlock.querySelector('.dataset-enabled').value = 'true';
    mockBlock.querySelector('.dataset-result-shape').value = dataset.result_shape || 'flat';

    if (typeof dataset.source === 'string') {
        mockBlock.querySelector('.dataset-source-mode').value = 'ref';
        mockBlock.querySelector('.dataset-source-ref').value = dataset.source;
    } else {
        mockBlock.querySelector('.dataset-source-mode').value = 'inline';
        mockBlock.querySelector('.dataset-source-inline-json').value = JSON.stringify(dataset.source || {}, null, 2);
    }

    const lookup = dataset.lookup || {};
    mockBlock.querySelector('.dataset-lookup-mode').value = lookup.mode || 'one';
    mockBlock.querySelector('.dataset-on-not-exists').value = lookup.on_not_exists || 'skip_step';
    mockBlock.querySelector('.dataset-not-found-scope').value = lookup.not_found_scope || 'all';
    mockBlock.querySelector('.dataset-allow-many').value = lookup.allow_many_per_key ? 'true' : 'false';

    const keysList = mockBlock.querySelector('.dataset-keys-list');
    keysList.innerHTML = '';
    if (lookup.key && typeof lookup.key === 'object' && !Array.isArray(lookup.key)) {
        Object.entries(lookup.key).forEach(([k, v]) => {
            const row = datasetKeyRowTemplate();
            row.querySelector('.dataset-key-name').value = String(k);
            row.querySelector('.dataset-key-value').value = String(v);
            keysList.appendChild(row);
        });
    }

    const manyList = mockBlock.querySelector('.dataset-many-list');
    manyList.innerHTML = '';
    if (Array.isArray(lookup.keys)) {
        lookup.keys.forEach((keyMap) => {
            const row = datasetManyRowTemplate();
            row.querySelector('.dataset-many-json').value = JSON.stringify(keyMap || {}, null, 2);
            manyList.appendChild(row);
        });
    }

    const actionRow = mockBlock.closest('.action-row');
    if (actionRow) updateDatasetBlock(actionRow);
}

function setResponseSpecIntoMockBlock(mockBlock, response) {
    if (!response || typeof response !== 'object') return;
    mockBlock.querySelector('.resp-status').value = response.status_code ?? 200;
    if (response.headers !== undefined) {
        if (typeof response.headers === 'string') {
            mockBlock.querySelector('.resp-headers').value = response.headers;
        } else {
            mockBlock.querySelector('.resp-headers').value = JSON.stringify(response.headers, null, 2);
        }
    }

    const bodyKindEl = mockBlock.querySelector('.resp-body-kind');
    const bodyEl = mockBlock.querySelector('.resp-body');
    if (response.json !== undefined) {
        bodyKindEl.value = 'json';
        bodyEl.value = JSON.stringify(response.json, null, 2);
    } else if (response.text !== undefined) {
        bodyKindEl.value = 'text';
        bodyEl.value = String(response.text ?? '');
    } else if (response.body_base64 !== undefined) {
        bodyKindEl.value = 'body_base64';
        bodyEl.value = String(response.body_base64 ?? '');
    } else if (response.body !== undefined) {
        bodyKindEl.value = 'body';
        bodyEl.value = typeof response.body === 'string' ? response.body : JSON.stringify(response.body, null, 2);
    } else {
        bodyKindEl.value = 'none';
        bodyEl.value = '';
    }
}

function setResponseMatchIntoProxyBlock(proxyBlock, matcher) {
    if (!matcher || typeof matcher !== 'object') {
        proxyBlock.querySelector('.resp-status-mode').value = 'none';
        proxyBlock.querySelector('.resp-status-a').value = '';
        proxyBlock.querySelector('.resp-status-b').value = '';
        proxyBlock.querySelector('.resp-status-list').value = '';
        proxyBlock.querySelector('.resp-match-extra').value = '';
        return;
    }

    const status = matcher.status_code;
    const extras = {...matcher};
    delete extras.status_code;

    if (status && typeof status === 'object') {
        if (status.eq !== undefined) {
            proxyBlock.querySelector('.resp-status-mode').value = 'eq';
            proxyBlock.querySelector('.resp-status-a').value = String(status.eq);
            proxyBlock.querySelector('.resp-status-b').value = '';
            proxyBlock.querySelector('.resp-status-list').value = '';
        } else if (status.gte !== undefined || status.lte !== undefined) {
            proxyBlock.querySelector('.resp-status-mode').value = 'range';
            proxyBlock.querySelector('.resp-status-a').value = status.gte ?? '';
            proxyBlock.querySelector('.resp-status-b').value = status.lte ?? '';
            proxyBlock.querySelector('.resp-status-list').value = '';
        } else if (Array.isArray(status.in)) {
            proxyBlock.querySelector('.resp-status-mode').value = 'in';
            proxyBlock.querySelector('.resp-status-list').value = status.in.join(',');
            proxyBlock.querySelector('.resp-status-a').value = '';
            proxyBlock.querySelector('.resp-status-b').value = '';
        } else {
            proxyBlock.querySelector('.resp-status-mode').value = 'none';
        }
    } else {
        proxyBlock.querySelector('.resp-status-mode').value = 'none';
    }

    proxyBlock.querySelector('.resp-match-extra').value = Object.keys(extras).length > 0 ? JSON.stringify(extras, null, 2) : '';
}


function buildMatcherRows(container) {
    const out = [];
    container.querySelectorAll('.matcher-row').forEach((row) => {
        const key = row.querySelector('.matcher-key').value.trim();
        if (!key) return;
        const op = row.querySelector('.matcher-op').value;
        const rawValue = row.querySelector('.matcher-value').value.trim();

        const item = {key};

        if (op === 'exists' || op === 'not_exists') {
            item[op] = true;
        } else if (op === 'exact') {
            if (!rawValue) throw new Error(`matcher ${key}: value required for exact`);
            if (rawValue.startsWith('[')) {
                const values = parseJson(rawValue, `matcher ${key} exact`);
                if (!Array.isArray(values) || !values.every((v) => typeof v === 'string')) {
                    throw new Error(`matcher ${key}: exact array must contain only strings`);
                }
                item.exact = values;
            } else {
                item.exact = rawValue;
            }
        } else if (op === 'in' || op === 'not_in') {
            if (!rawValue) throw new Error(`matcher ${key}: value required for ${op}`);
            let values;
            if (rawValue.startsWith('[')) {
                values = parseJson(rawValue, `matcher ${key} ${op}`);
                if (!Array.isArray(values)) throw new Error(`matcher ${key}: ${op} must be array`);
            } else {
                values = rawValue.split(',').map((v) => parseScalar(v.trim())).filter((v) => v !== '');
            }
            item[op] = values;
        } else {
            if (!rawValue) throw new Error(`matcher ${key}: value required for ${op}`);
            item[op] = parseScalar(rawValue);
        }

        const bind = row.querySelector('.matcher-bind').value.trim();
        if (bind) item.bind = bind;

        out.push(item);
    });
    return out;
}

function buildVariables(container) {
    const out = [];
    container.querySelectorAll('.variable-row').forEach((row) => {
        const varName = row.querySelector('.var-name').value.trim();
        if (!varName) return;
        const cast = row.querySelector('.var-cast').value;
        const item = {
            var: varName,
            cast,
            on_error: row.querySelector('.var-on-error').value,
        };

        if (cast === 'list') {
            item.separator = row.querySelector('.var-separator').value || ',';
            item.item_cast = row.querySelector('.var-item-cast').value || 'string';
        }

        if (item.on_error === 'use_default') {
            item.default = parseJson(row.querySelector('.var-default').value, `variables.${varName}.default`);
        }

        out.push(item);
    });
    return out;
}

function buildMutatorBinding(block) {
    const source = block.querySelector('.mutator-source').value;
    if (source === 'none') return null;
    if (source === 'ref') {
        const ref = block.querySelector('.mutator-ref').value.trim();
        if (!ref) throw new Error('mutator ref is required');
        return ref;
    }
    const inlineMutator = parseJson(block.querySelector('.mutator-inline-json').value, 'inline mutator');
    if (inlineMutator === null || Array.isArray(inlineMutator) || typeof inlineMutator !== 'object') {
        throw new Error('inline mutator must be JSON object');
    }
    return inlineMutator;
}

function buildResponseMatch(proxyBlock) {
    const mode = proxyBlock.querySelector('.resp-status-mode').value;
    const extraRaw = proxyBlock.querySelector('.resp-match-extra').value.trim();
    let matcher = {};

    if (mode !== 'none') {
        if (mode === 'eq') {
            const v = proxyBlock.querySelector('.resp-status-a').value.trim();
            if (!v) throw new Error('response_match status eq requires status A');
            matcher.status_code = {eq: Number(v)};
        } else if (mode === 'range') {
            const a = proxyBlock.querySelector('.resp-status-a').value.trim();
            const b = proxyBlock.querySelector('.resp-status-b').value.trim();
            if (!a || !b) throw new Error('response_match range requires status A and B');
            matcher.status_code = {gte: Number(a), lte: Number(b)};
        } else if (mode === 'in') {
            const list = proxyBlock.querySelector('.resp-status-list').value.trim();
            if (!list) throw new Error('response_match in requires list');
            matcher.status_code = {in: list.split(',').map((item) => Number(item.trim())).filter((n) => !Number.isNaN(n))};
        }
    }

    if (extraRaw) {
        const extra = parseJson(extraRaw, 'response_match extra');
        if (extra === null || Array.isArray(extra) || typeof extra !== 'object') {
            throw new Error('response_match extra must be JSON object');
        }
        matcher = {...matcher, ...extra};
    }

    return Object.keys(matcher).length > 0 ? matcher : null;
}

function buildActionHandler(block) {
    const mode = block.querySelector('.handler-mode').value;
    if (mode === 'none') return null;
    if (mode === 'skip') return 'skip';
    if (mode === 'drop_request') return 'drop_request';
    if (mode === 'action_id') {
        const actionId = block.querySelector('.handler-event-id').value.trim();
        if (!actionId) throw new Error('handler action_id requires action id');
        return actionId;
    }
    const inlineAction = parseJson(block.querySelector('.handler-inline-json').value, 'inline action handler');
    if (inlineAction === null || Array.isArray(inlineAction) || typeof inlineAction !== 'object') {
        throw new Error('inline action handler must be JSON object');
    }
    return inlineAction;
}

function buildResponseSpec(mockBlock) {
    const statusRaw = mockBlock.querySelector('.resp-status').value.trim();
    const headersRaw = mockBlock.querySelector('.resp-headers').value;
    const bodyKind = mockBlock.querySelector('.resp-body-kind').value;
    const bodyRaw = mockBlock.querySelector('.resp-body').value;

    const response = {
        status_code: /^\d+$/.test(statusRaw) ? Number(statusRaw) : statusRaw,
    };

    const headers = parseMaybeJsonOrString(headersRaw);
    if (headers !== null) {
        response.headers = headers;
    }

    if (bodyKind === 'json') {
        response.json = parseJson(bodyRaw, 'response.json');
    } else if (bodyKind === 'text') {
        response.text = bodyRaw;
    } else if (bodyKind === 'body') {
        response.body = parseMaybeJsonOrString(bodyRaw);
    } else if (bodyKind === 'body_base64') {
        response.body_base64 = String(bodyRaw || '').trim();
    }

    return response;
}

function buildStateSpec(actionRow) {
    const block = actionRow.querySelector('.state-block');
    const enabled = block.querySelector('.state-enabled').value === 'true';
    if (!enabled) return null;

    const source = block.querySelector('.state-machine-source').value;
    let machine;
    if (source === 'ref') {
        machine = block.querySelector('.state-machine-ref').value.trim();
        if (!machine) throw new Error('state.machine id is required');
    } else {
        machine = parseJson(block.querySelector('.state-machine-inline-json').value, 'state.machine inline');
        if (machine === null || Array.isArray(machine) || typeof machine !== 'object') {
            throw new Error('state.machine inline must be JSON object');
        }
    }

    const state = {machine};

    const allowPhasesRaw = block.querySelector('.state-allow-phases').value.trim();
    if (allowPhasesRaw) {
        state.allow_phases = allowPhasesRaw.split(',').map((item) => item.trim()).filter(Boolean);
    }

    const lock = {};
    const wait = block.querySelector('.state-lock-wait').value.trim();
    const lease = block.querySelector('.state-lock-lease').value.trim();
    const poll = block.querySelector('.state-lock-poll').value.trim();
    if (wait) lock.wait_timeout_ms = Number(wait);
    if (lease) lock.lease_ms = Number(lease);
    if (poll) lock.poll_interval_ms = Number(poll);
    if (Object.keys(lock).length > 0) {
        state.lock = lock;
    }

    const overridesRaw = block.querySelector('.state-phase-overrides').value.trim();
    if (overridesRaw) {
        const overrides = parseJson(overridesRaw, 'state.phase_overrides');
        if (overrides === null || Array.isArray(overrides) || typeof overrides !== 'object') {
            throw new Error('state.phase_overrides must be JSON object');
        }
        state.phase_overrides = overrides;
    }

    return state;
}

function buildDatasetBinding(mockBlock) {
    const enabled = mockBlock.querySelector('.dataset-enabled').value === 'true';
    if (!enabled) return null;

    const sourceMode = mockBlock.querySelector('.dataset-source-mode').value;
    let source;
    if (sourceMode === 'ref') {
        source = mockBlock.querySelector('.dataset-source-ref').value.trim();
        if (!source) throw new Error('dataset.source ref is required');
    } else {
        source = parseJson(mockBlock.querySelector('.dataset-source-inline-json').value, 'dataset.source inline');
        if (source === null || Array.isArray(source) || typeof source !== 'object') {
            throw new Error('dataset.source inline must be JSON object');
        }
    }

    const lookupMode = mockBlock.querySelector('.dataset-lookup-mode').value;
    const lookup = {
        mode: lookupMode,
    };
    const onNotExists = mockBlock.querySelector('.dataset-on-not-exists').value;
    const notFoundScope = mockBlock.querySelector('.dataset-not-found-scope').value;
    const allowManyPerKey = mockBlock.querySelector('.dataset-allow-many').value === 'true';
    if (onNotExists !== 'skip_step') lookup.on_not_exists = onNotExists;
    if (notFoundScope !== 'all') lookup.not_found_scope = notFoundScope;
    if (allowManyPerKey) lookup.allow_many_per_key = true;

    if (lookupMode === 'one') {
        const key = {};
        mockBlock.querySelectorAll('.dataset-key-row').forEach((row) => {
            const fieldName = row.querySelector('.dataset-key-name').value.trim();
            const fieldValue = row.querySelector('.dataset-key-value').value.trim();
            if (!fieldName) return;
            if (!fieldValue) throw new Error(`dataset lookup key '${fieldName}' must have value`);
            key[fieldName] = fieldValue;
        });
        if (Object.keys(key).length === 0) throw new Error('dataset lookup.mode=one requires at least one key field');
        lookup.key = key;
    } else {
        const keys = [];
        mockBlock.querySelectorAll('.dataset-many-row').forEach((row) => {
            const keyMap = parseJson(row.querySelector('.dataset-many-json').value, 'dataset lookup keys[]');
            if (keyMap === null || Array.isArray(keyMap) || typeof keyMap !== 'object') {
                throw new Error('dataset lookup keys[] item must be JSON object');
            }
            keys.push(keyMap);
        });
        if (keys.length === 0) throw new Error('dataset lookup.mode=many requires at least one keys[] item');
        lookup.keys = keys;
    }

    const binding = {
        source,
        lookup,
    };
    const resultShape = mockBlock.querySelector('.dataset-result-shape').value;
    if (resultShape !== 'flat') binding.result_shape = resultShape;
    return binding;
}

function buildInlineAction(actionRow) {
    const actionDo = actionRow.querySelector('.action-do').value;
    const actionId = actionRow.querySelector('.action-id').value.trim();

    if (actionDo === 'REDIRECT') {
        const redirectBlock = actionRow.querySelector('.action-redirect');
        const url = redirectBlock.querySelector('.redirect-url').value.trim();
        if (!url) throw new Error('REDIRECT action requires url');
        const out = {
            do: 'REDIRECT',
            status_code: Number(redirectBlock.querySelector('.redirect-status').value || '307'),
            url,
        };
        if (actionId) out.id = actionId;
        return out;
    }

    if (actionDo === 'MOCK') {
        const mockBlock = actionRow.querySelector('.action-mock');
        const out = {
            do: 'MOCK',
            response: buildResponseSpec(mockBlock),
        };
        if (actionId) out.id = actionId;

        const dataset = buildDatasetBinding(mockBlock);
        if (dataset) out.dataset = dataset;

        const responseModify = buildMutatorBinding(mockBlock.querySelector('.response-mutator-block'));
        if (responseModify) out.response_modify = responseModify;

        const state = buildStateSpec(actionRow);
        if (state) out.state = state;
        return out;
    }

    const proxyBlock = actionRow.querySelector('.action-proxy');
    const out = {do: 'PROXY'};
    if (actionId) out.id = actionId;
    if (proxyBlock.querySelector('.proxy-patch-cors').value === 'true') {
        out.patch_cors = true;
    }

    const requestModify = buildMutatorBinding(proxyBlock.querySelector('.request-mutator-block'));
    if (requestModify) out.request_modify = requestModify;

    const responseMatch = buildResponseMatch(proxyBlock);
    if (responseMatch) out.response_match = responseMatch;

    const responseModify = buildMutatorBinding(proxyBlock.querySelector('.response-mutator-block'));
    if (responseModify) out.response_modify = responseModify;

    const timeoutHandler = buildActionHandler(proxyBlock.querySelector('.handler-timeout'));
    if (timeoutHandler) out.on_timeout = timeoutHandler;

    const tlsHandler = buildActionHandler(proxyBlock.querySelector('.handler-tls'));
    if (tlsHandler) out.on_tls_error = tlsHandler;

    const networkHandler = buildActionHandler(proxyBlock.querySelector('.handler-network'));
    if (networkHandler) out.on_network_error = networkHandler;

    const disconnectHandler = buildActionHandler(proxyBlock.querySelector('.handler-disconnect'));
    if (disconnectHandler) out.on_disconnect = disconnectHandler;

    const state = buildStateSpec(actionRow);
    if (state) out.state = state;

    return out;
}

function buildActions(container) {
    const actions = [];
    container.querySelectorAll('.action-row').forEach((row) => {
        const source = row.querySelector('.action-source').value;
        if (source === 'ref') {
            const ref = row.querySelector('.action-ref').value.trim();
            if (!ref) throw new Error('action ref is required');
            actions.push(ref);
            return;
        }
        actions.push(buildInlineAction(row));
    });
    if (actions.length === 0) throw new Error('route.actions must not be empty');
    return actions;
}

function buildRouteEntryFromModal() {
    const id = byId('modal-entry-id').value.trim();
    const path = byId('modal-path').value.trim();
    const methods = parseMethods(byId('modal-methods').value);
    if (!path) throw new Error('path is required');

    const route = {
        match: {path},
        actions: buildActions(byId('modal-actions')),
    };
    if (id) route.id = id;

    if (methods !== null) {
        route.match.method = methods;
    }

    const headers = buildMatcherRows(byId('modal-header-matchers'));
    if (headers.length > 0) route.match.headers = headers;

    const query = buildMatcherRows(byId('modal-query-matchers'));
    if (query.length > 0) route.match.query = query;

    const bodyMatcherRaw = byId('modal-body-matcher-json').value.trim();
    if (bodyMatcherRaw) {
        const bodyMatcher = parseJson(bodyMatcherRaw, 'body matcher');
        if (bodyMatcher === null || Array.isArray(bodyMatcher) || typeof bodyMatcher !== 'object') {
            throw new Error('body matcher must be JSON object');
        }
        route.match.body = bodyMatcher;
    }

    const variables = buildVariables(byId('modal-variables'));
    if (variables.length > 0) route.variables = variables;

    return {kind: 'route', payload: route};
}

function buildListenEntryFromModal() {
    const id = byId('modal-entry-id').value.trim();
    const path = byId('modal-path').value.trim();
    const methods = parseMethods(byId('modal-methods').value);
    if (!path) throw new Error('path is required');

    const listen = {
        match: {path},
        capture: {
            request_body: byId('modal-listen-request-body').value === 'true',
            response_body: byId('modal-listen-response-body').value === 'true',
        },
    };
    if (id) listen.id = id;

    if (methods !== null) {
        listen.match.method = methods;
    }

    return {kind: 'listen', payload: listen};
}

function buildEntryFromModal() {
    const type = byId('modal-entry-type').value;
    return type === 'listen' ? buildListenEntryFromModal() : buildRouteEntryFromModal();
}

function updateModalTypeVisibility() {
    const type = byId('modal-entry-type').value;
    byId('modal-route-only').style.display = type === 'route' ? 'block' : 'none';
    byId('modal-listen-only').style.display = type === 'listen' ? 'block' : 'none';
}

let actionCounter = 1;

function addActionRow() {
    const row = actionRowTemplate(actionCounter++);
    byId('modal-actions').appendChild(row);
    return row;
}

function resetModal() {
    byId('modal-entry-type').value = 'route';
    byId('modal-entry-id').value = '';
    byId('modal-methods').value = 'POST';
    byId('modal-path').value = '^~ /api/orders/';
    byId('modal-body-matcher-json').value = '';
    byId('modal-listen-request-body').value = 'true';
    byId('modal-listen-response-body').value = 'true';

    byId('modal-header-matchers').innerHTML = '';
    byId('modal-query-matchers').innerHTML = '';
    byId('modal-variables').innerHTML = '';
    byId('modal-actions').innerHTML = '';

    actionCounter = 1;
    addActionRow();
    byId('modal-actions').querySelector('.action-do').value = 'MOCK';
    updateActionRow(byId('modal-actions').querySelector('.action-row'));

    updateModalTypeVisibility();
    writeOut('modal-out', {message: 'Форма сброшена'});
}

function openModal() {
    byId('rule-modal').classList.add('open');
    byId('rule-modal').setAttribute('aria-hidden', 'false');
}

function closeModal() {
    byId('rule-modal').classList.remove('open');
    byId('rule-modal').setAttribute('aria-hidden', 'true');
}

function appendEntryToSchema(schema, entry) {
    const next = normalizeSchema(schema);
    if (entry.kind === 'route') {
        next.routes.push(entry.payload);
    } else {
        next.listen_taps.push(entry.payload);
    }
    return next;
}

function renderEventEntries(entries) {
    if (!Array.isArray(entries) || entries.length === 0) return '';
    return `<ul class="event-log-list">${entries.map((item) => {
        const level = String(item.level || 'INFO').toUpperCase();
        const rawId = String(item.entry_id || '');
        const shortId = rawId.slice(-6);
        const idHtml = `<span class="event-id" title="${escapeHtml(rawId || '-')}">${escapeHtml(shortId)}</span>`;
        const dataText = item.data && Object.keys(item.data).length > 0
            ? `<div class="mono" style="margin-top:4px;">${escapeHtml(JSON.stringify(item.data))}</div>`
            : '';
        const messageText = item.message ? ` - ${escapeHtml(String(item.message))}` : '';
        return `<li class="event-log-item">
          <span class="event-log-level ${escapeHtml(level)}">${escapeHtml(level)}</span>
          <span class="mono">${escapeHtml(shortTime(item.timestamp_utc))}</span>
          <span style="margin-left:6px;">${escapeHtml(item.event || '-')}</span>${idHtml}${messageText}
          ${dataText}
        </li>`;
    }).join('')}</ul>`;
}

function tsMs(iso) {
    if (!iso) return null;
    const ms = Date.parse(iso);
    return Number.isNaN(ms) ? null : ms;
}

function collectNodeMetrics(node) {
    const ownTimes = (Array.isArray(node.events) ? node.events : [])
        .map((item) => tsMs(item.timestamp_utc))
        .filter((v) => v !== null);
    const children = Array.isArray(node.children) ? node.children : [];
    let latestMs = ownTimes.length > 0 ? Math.max(...ownTimes) : null;
    let descendantEventsCount = 0;
    for (const child of children) {
        const childMetrics = collectNodeMetrics(child);
        descendantEventsCount += childMetrics.totalEventsCount;
        if (childMetrics.latestMs !== null && (latestMs === null || childMetrics.latestMs > latestMs)) {
            latestMs = childMetrics.latestMs;
        }
    }
    return {
        latestMs,
        ownEventsCount: ownTimes.length,
        totalEventsCount: ownTimes.length + descendantEventsCount,
        descendantEventsCount,
    };
}

function renderTraceNode(node) {
    if (!node || typeof node !== 'object') return '';
    const title = node.name || node.kind || node.context_id || 'context';
    const rawContextId = String(node.context_id || '');
    const shortContextId = rawContextId.slice(-6);
    const children = Array.isArray(node.children) ? node.children : [];
    const events = Array.isArray(node.events) ? node.events : [];
    const childrenHtml = children.map((child) => renderTraceNode(child)).join('');
    const eventsHtml = renderEventEntries(events);
    const metrics = collectNodeMetrics(node);
    const startMs = tsMs(node.created_at_utc);
    let durationHtml = '';
    if (startMs !== null && metrics.latestMs !== null && metrics.descendantEventsCount > 0 && metrics.latestMs >= startMs) {
        durationHtml = `<span class="event-duration">duration: ${metrics.latestMs - startMs} ms</span>`;
    }
    const summary = `
        <span class="event-kind">${escapeHtml(node.kind || 'context')}</span>
        <span>${escapeHtml(title)}</span>
        <span class="mono" style="color:#64748b;" title="${escapeHtml(rawContextId || '-')}">${escapeHtml(shortContextId)}</span>
        <span style="color:#64748b;">events: ${events.length}, children: ${children.length}${durationHtml ? `, ${durationHtml}` : ''}</span>
      `;
    return `<details class="event-node">
        <summary class="event-summary">${summary}</summary>
        ${eventsHtml}
        ${childrenHtml}
      </details>`;
}

function renderEventTraces(traces) {
    const out = byId('event-tree-out');
    if (!Array.isArray(traces) || traces.length === 0) {
        out.innerHTML = '<div class="muted">Нет событий</div>';
        return;
    }
    out.innerHTML = traces.map((trace) => renderTraceNode(trace)).join('');
}

async function refreshSchemaMeta() {
    const meta = await call('/rules/version');
    byId('schema-next-version').value = `${Math.max(1, Number(meta.version || 0) + 1)}`;
    byId('schema-version-value').textContent = `${meta.version}`;
    byId('routes-count-value').textContent = `${meta.routes_count}`;
    byId('listen-count-value').textContent = `${meta.listen_taps_count}`;
    byId('schema-routes-count').value = `${meta.routes_count} / ${meta.listen_taps_count}`;
    return meta;
}

async function loadSchemaToBuffer() {
    const payload = await call('/rules');
    const schema = normalizeSchema(payload.schema || {});
    writeSchemaBuffer(schema);
    await refreshSchemaMeta();
    writeOut('schema-out', payload);
    return payload;
}

async function applySchemaBuffer() {
    const version = Number(byId('schema-next-version').value || '1');
    const schema = readSchemaBuffer();
    const out = await call(`/rules/replace?version=${version}`, {
        method: 'POST',
        body: JSON.stringify(schema),
    });
    await refreshSchemaMeta();
    writeOut('schema-out', out);
    return out;
}


async function refreshHealth() {
    const health = await call('/health');
    byId('health-value').innerHTML = `<span class="pill ok">${escapeHtml(health.status || 'ok')}</span>`;
    return health;
}

async function refreshDatasetsMeta() {
    const payload = await call('/datasets');
    byId('datasets-count-value').textContent = `${payload.count}`;
    byId('dataset-ids').textContent = (payload.dataset_ids || []).join('\n');
    return payload;
}

async function refreshTraffic() {
    const requestLimit = Number(byId('request-limit').value || '30');
    const payload = await call(`/event-logs?limit=${requestLimit}`);
    renderEventTraces(payload.traces || []);
    return payload;
}

async function refreshEventLogStats() {
    const payload = await call('/event-logs/stats');
    const stats = payload.stats || {};
    byId('eventlog-queue-value').value = String(stats.queue_size ?? '-');
    byId('eventlog-queue-max-value').value = String(stats.queue_max_size ?? '-');
    byId('eventlog-dropped-value').value = String(stats.dropped_events ?? '-');
    const workerAlive = stats.worker_alive;
    byId('eventlog-worker-value').value = workerAlive === true ? 'alive' : workerAlive === false ? 'stopped' : '-';
    return payload;
}

async function refreshListen() {
    const limit = Number(byId('listen-limit').value || '30');
    const payload = await call(`/listen-events?limit=${limit}`);
    writeOut('listen-out', payload);
    return payload;
}

async function refreshAll() {
    try {
        const [health, meta, schemaPayload, datasets, traffic, eventLogStats] = await Promise.all([
            refreshHealth(),
            refreshSchemaMeta(),
            call('/rules'),
            refreshDatasetsMeta(),
            refreshTraffic(),
            refreshEventLogStats(),
        ]);
        const schema = normalizeSchema(schemaPayload.schema || {});
        writeSchemaBuffer(schema);
        writeOut('top-out', {
            health,
            meta,
            datasets_count: datasets.count,
            traffic_summary: {
                traces_count: traffic.count,
            },
            event_log_stats: eventLogStats.stats || {},
        });
    } catch (err) {
        writeOut('top-out', `Refresh failed: ${err.message}`);
    }
}

byId('load-schema').onclick = async () => {
    try {
        await loadSchemaToBuffer();
    } catch (err) {
        writeOut('schema-out', `Load failed: ${err.message}`);
    }
};

byId('apply-schema').onclick = async () => {
    try {
        await applySchemaBuffer();
    } catch (err) {
        writeOut('schema-out', `Apply failed: ${err.message}`);
    }
};

byId('clear-schema').onclick = () => {
    writeSchemaBuffer(clone(EMPTY_SCHEMA));
    writeOut('schema-out', {message: 'Schema buffer reset to empty schema'});
};


byId('dataset-add-item').onclick = () => {
    try {
        const key = byId('dataset-item-key').value.trim();
        if (!key) throw new Error('dataset item key is required');
        const value = parseJson(byId('dataset-item-value').value, 'dataset-item-value');
        const draft = parseJson(byId('dataset-json').value, 'dataset-json', {});
        if (draft === null || Array.isArray(draft) || typeof draft !== 'object') {
            throw new Error('dataset draft must be object');
        }
        draft[key] = value;
        byId('dataset-json').value = JSON.stringify(draft, null, 2);
        writeOut('datasets-out', {message: `key '${key}' added/updated`, size: Object.keys(draft).length});
    } catch (err) {
        writeOut('datasets-out', `Draft update failed: ${err.message}`);
    }
};

byId('dataset-remove-item').onclick = () => {
    try {
        const key = byId('dataset-item-key').value.trim();
        if (!key) throw new Error('dataset item key is required');
        const draft = parseJson(byId('dataset-json').value, 'dataset-json', {});
        if (draft === null || Array.isArray(draft) || typeof draft !== 'object') {
            throw new Error('dataset draft must be object');
        }
        delete draft[key];
        byId('dataset-json').value = JSON.stringify(draft, null, 2);
        writeOut('datasets-out', {message: `key '${key}' removed`, size: Object.keys(draft).length});
    } catch (err) {
        writeOut('datasets-out', `Draft update failed: ${err.message}`);
    }
};

byId('dataset-clear-draft').onclick = () => {
    byId('dataset-json').value = '{}';
    writeOut('datasets-out', {message: 'dataset draft cleared'});
};

byId('upsert-dataset').onclick = async () => {
    try {
        const datasetId = byId('dataset-id').value.trim();
        if (!datasetId) throw new Error('dataset id is required');
        const payload = parseJson(byId('dataset-json').value, 'dataset-json', {});
        if (payload === null || Array.isArray(payload) || typeof payload !== 'object') {
            throw new Error('dataset-json must be object');
        }
        const out = await call(`/datasets/${encodeURIComponent(datasetId)}`, {
            method: 'PUT',
            body: JSON.stringify(payload),
        });
        await refreshDatasetsMeta();
        writeOut('datasets-out', out);
    } catch (err) {
        writeOut('datasets-out', `Upsert failed: ${err.message}`);
    }
};

byId('get-dataset').onclick = async () => {
    try {
        const datasetId = byId('dataset-id').value.trim();
        if (!datasetId) throw new Error('dataset id is required');
        const out = await call(`/datasets/${encodeURIComponent(datasetId)}`);
        byId('dataset-json').value = JSON.stringify(out.data || {}, null, 2);
        writeOut('datasets-out', out);
    } catch (err) {
        writeOut('datasets-out', `Get failed: ${err.message}`);
    }
};

byId('delete-dataset').onclick = async () => {
    try {
        const datasetId = byId('dataset-id').value.trim();
        if (!datasetId) throw new Error('dataset id is required');
        const out = await call(`/datasets/${encodeURIComponent(datasetId)}`, {method: 'DELETE'});
        await refreshDatasetsMeta();
        writeOut('datasets-out', out);
    } catch (err) {
        writeOut('datasets-out', `Delete failed: ${err.message}`);
    }
};

byId('load-traffic').onclick = async () => {
    try {
        const out = await refreshTraffic();
        const stats = await refreshEventLogStats();
        writeOut('top-out', {
            message: 'event log refreshed',
            traces_count: out.count,
            event_log_stats: stats.stats || {}
        });
    } catch (err) {
        writeOut('top-out', `Traffic refresh failed: ${err.message}`);
    }
};

byId('load-listen').onclick = async () => {
    try {
        await refreshListen();
    } catch (err) {
        writeOut('listen-out', `Listen refresh failed: ${err.message}`);
    }
};

byId('refresh-all').onclick = refreshAll;

byId('open-rule-modal').onclick = () => {
    openModal();
    writeOut('modal-out', {message: 'Заполните форму и добавьте route/listen в buffer или сразу примените.'});
};
byId('close-rule-modal').onclick = closeModal;
byId('modal-cancel').onclick = closeModal;

byId('modal-entry-type').onchange = updateModalTypeVisibility;
byId('add-header-matcher').onclick = () => byId('modal-header-matchers').appendChild(matcherRowTemplate('Header matcher'));
byId('add-query-matcher').onclick = () => byId('modal-query-matchers').appendChild(matcherRowTemplate('Query matcher'));
byId('add-variable').onclick = () => byId('modal-variables').appendChild(variableRowTemplate());
byId('add-action').onclick = () => addActionRow();

byId('modal-reset').onclick = resetModal;

byId('modal-add-buffer').onclick = () => {
    try {
        const entry = buildEntryFromModal();
        const schema = readSchemaBuffer();
        const next = appendEntryToSchema(schema, entry);
        writeSchemaBuffer(next);
        writeOut('modal-out', {message: 'Entry added to schema buffer', entry});
        closeModal();
    } catch (err) {
        writeOut('modal-out', `Add to buffer failed: ${err.message}`);
    }
};

byId('modal-apply').onclick = async () => {
    try {
        const entry = buildEntryFromModal();
        const schema = readSchemaBuffer();
        const next = appendEntryToSchema(schema, entry);
        writeSchemaBuffer(next);
        const out = await applySchemaBuffer();
        await loadSchemaToBuffer();
        writeOut('modal-out', {message: 'Entry applied via schema buffer', entry, result: out});
        closeModal();
    } catch (err) {
        writeOut('modal-out', `Apply failed: ${err.message}`);
    }
};

resetModal();
writeSchemaBuffer(clone(EMPTY_SCHEMA));
if (typeof window.initHeroCat === 'function') {
    window.initHeroCat();
}
refreshAll();
refreshListen();
