/**
 * Cat animation for Minow Admin UI.
 *
 * Sprite art attribution:
 * "Gray cat asset pack" by Krystsina Staselovich
 * License: Creative Commons Attribution 4.0 (CC BY 4.0)
 * Source: https://opengameart.org/content/gray-cat-asset-pack
 */
(function () {
    const SPRITE_BASE = '/minow/admin/assets/img/cat_ccby/';
    const DEFAULT_SPRITE_URL = `${SPRITE_BASE}idle.png`;
    const FRAME_SIZE = 64;
    const MAX_UP_JUMP_PX = FRAME_SIZE * 2;
    const MAX_DOWN_JUMP_PX = Math.round(FRAME_SIZE * 2.4);
    const JUMP_PREP_MS = 1000;
    const UP_JUMP_SIDE_ARC_PX = 22;
    const DOWN_JUMP_SIDE_ARC_PX = 14;
    const JUMP_RUNUP_DISTANCE_PX = 22;
    const JUMP_RUNUP_MIN_SPEED_PX_S = 18;
    const JUMP_RUNUP_MAX_SPEED_PX_S = 142;
    const JUMP_RUNUP_ACCEL_PX_S2 = 300;
    const YARN_POUNCE_MIN_ABOVE_PX = 10;
    const YARN_POUNCE_MAX_DX_PX = 96;
    const YARN_POUNCE_MAX_DISTANCE_PX = 152;
    const YARN_POUNCE_AIR_MS = 760;
    const YARN_POUNCE_COOLDOWN_MS = 1700;
    const HOP_APEX_MIN_PX = 26;
    const HOP_APEX_MAX_PX = 46;
    const SCENE_MIN_RUNTIME_MS = 4200;
    const HUNT_MIN_RUNTIME_MS = 3200;
    const SCENE_TO_HUNT_DISTANCE_PX = 238;
    const JUMP_GRAVITY_PX_S2 = 520;
    const JUMP_MIN_SPEED_PX_S = 42;
    const JUMP_MAX_SPEED_MULT = 2.45;
    const FACING_TURN_IDLE_MS = 1000;
    const IDLE_STILL_SPEED_PX_S = 3.2;
    const IDLE_FREEZE_AFTER_MS = 700;
    const NAV_ANCHOR_IDS = [
        'health-value',
        'schema-version-value',
        'routes-count-value',
        'listen-count-value',
        'actions-count-value',
        'datasets-count-value',
        'top-out',
        'hero-nap',
    ];
    const STATIC_POSES = new Set(['sleep', 'sit', 'groom']);
    const BLOCK_LOCK_POSES = new Set(['sleep', 'sit', 'groom', 'rub', 'idle']);

    const SHEETS = {
        idle: {files: ['cat_idle.png', 'idle.png']},
        walk: {files: ['cat_walk.png', 'walk.png', 'run.png']},
        run: {files: ['cat_run.png', 'run.png', 'walk.png']},
        jump: {files: ['cat_jump.png', 'jump.png']},
        sleep: {files: ['cat_sleep.png', 'sleep.png', 'idle.png']},
    };

    const ANIMS = {
        idle: {sheet: 'idle', fps: 7, seq: [0, 1, 2, 3, 4, 5, 6]},
        idle_static: {sheet: 'idle', fps: 1, seq: [0]},
        look: {sheet: 'idle', fps: 5, seq: [2, 1, 0, 1, 2, 3, 2]},
        sit: {sheet: 'idle', fps: 4, seq: [0, 1, 2, 1, 0]},
        sleep: {sheet: 'sleep', fps: 4, seq: [0, 0, 1, 1, 2, 1, 0]},
        walk: {sheet: 'walk', fps: 8, seq: [0, 1, 2, 3, 4, 5, 6]},
        stalk: {sheet: 'walk', fps: 6, seq: [0, 1, 2, 1, 2, 3, 2, 1]},
        run: {sheet: 'run', fps: 11, seq: [0, 1, 2, 3, 4, 5, 6]},
        // jump.png semantics: left frames = upward jump, right frames = downward jump
        jump_up: {sheet: 'jump', fps: 9, seq: [0, 1, 2, 3]},
        jump_down: {sheet: 'jump', fps: 9, seq: [3, 4, 5, 6]},
        pounce_up: {sheet: 'jump', fps: 10, seq: [1, 2, 3, 2]},
        pounce_down: {sheet: 'jump', fps: 10, seq: [3, 4, 5, 6]},
        // "lick" sheet is absent in current asset pack; reuse existing sheets.
        groom: {sheet: 'idle', fps: 6, seq: [3, 4, 5, 4, 3]},
        rub: {sheet: 'walk', fps: 6, seq: [0, 1, 2, 1, 0]},
    };

    function clamp(v, min, max) {
        return Math.max(min, Math.min(max, v));
    }

    function lerp(a, b, t) {
        return a + (b - a) * t;
    }

    function pick(arr) {
        if (!arr || !arr.length) return null;
        return arr[Math.floor(Math.random() * arr.length)];
    }

    function dist(a, b) {
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        return Math.hypot(dx, dy);
    }

    function normalize(x, y) {
        const d = Math.hypot(x, y) || 1;
        return {x: x / d, y: y / d};
    }

    async function probeImage(url) {
        return await new Promise((resolve) => {
            const img = new Image();
            img.onload = () => resolve({ok: true, width: img.naturalWidth || 0});
            img.onerror = () => resolve({ok: false, width: 0});
            img.src = url;
        });
    }

    async function resolveSheetAsset(sheetName) {
        const entry = SHEETS[sheetName];
        if (!entry) return {url: DEFAULT_SPRITE_URL, frames: 1};
        for (const file of entry.files) {
            const url = `${SPRITE_BASE}${file}`;
            const meta = await probeImage(url);
            if (meta.ok) {
                return {url, frames: Math.max(1, Math.floor(meta.width / FRAME_SIZE))};
            }
        }
        return {url: DEFAULT_SPRITE_URL, frames: 1};
    }

    function initHeroCat() {
        const panel = document.querySelector('.hero-panel');
        const playground = document.getElementById('hero-playground');
        const catEl = document.getElementById('hero-cat');
        const yarnEl = document.getElementById('hero-yarn');
        const spriteEl = catEl?.querySelector('.cat-sprite');
        if (!panel || !playground || !catEl || !yarnEl || !spriteEl) return;

        const scenariosRoot = window.HERO_CAT_SCENARIOS || {calm: [], active: []};
        const scenariosCalm = Array.isArray(scenariosRoot.calm) ? scenariosRoot.calm : [];
        const scenariosActive = Array.isArray(scenariosRoot.active) ? scenariosRoot.active : [];
        const huntRoot = window.HERO_CAT_HUNT_MODES || {};
        const huntDefaults = Object.assign(
            {
                decision_interval_ms: 180,
                mode_hold_ms: 900,
                wait_ms: 1000,
                repath_min_target_delta_px: 30,
                repath_min_remaining_px: 32,
            },
            huntRoot.defaults || {}
        );
        const huntModes = (Array.isArray(huntRoot.modes) ? huntRoot.modes : [])
            .filter((m) => m && typeof m.id === 'string')
            .slice()
            .sort((a, b) => Number(b.priority || 0) - Number(a.priority || 0));
        const huntModeById = new Map(huntModes.map((m) => [m.id, m]));
        const huntEnabledScenarioTypes = new Set(
            Array.isArray(huntRoot.enabled_scenarios)
                ? huntRoot.enabled_scenarios.filter((x) => typeof x === 'string')
                : ['yarn_stalk', 'run_jump', 'pounce_chase', 'maze_patrol']
        );
        const huntYarnSpeedRatio = clamp(Number((huntRoot.yarn_policy || {}).average_speed_ratio_to_cat || 0.76), 0.45, 0.95);

        const state = {
            bounds: panel.getBoundingClientRect(),
            mouseMoves: [],
            lastScenarioId: null,
            lastNow: 0,
            runtime: null,
            nextScenarioSwitchAt: 0,
            navBlocks: new Map(),
            navBlockCenters: new Map(),
            navBlocksLayer: null,
            topBounceEl: null,
            topBounceRect: null,
            navResizeObserver: null,
            navMutationObserver: null,
            catBlockLock: null,
            currentProjection: 'right',
            lastYarnHitAt: 0,
            catPounce: {
                phase: 'none',
                readyAt: 0,
                startAt: 0,
                airMs: YARN_POUNCE_AIR_MS,
                targetDx: 0,
                peakY: 0,
                cooldownUntil: 0,
                prepStartedAt: 0,
                runupDir: 1,
                runupTraveled: 0,
                facing: 'right',
            },
            hunt: {
                modeId: null,
                enteredAt: 0,
                armUntil: 0,
                nextRepathAt: 0,
                lastEvalAt: 0,
            },
            cat: {
                x: 26,
                y: 94,
                vx: 0,
                vy: 0,
                speed: 88,
                plan: null,
                gravityBias: 0,
                jumpState: {
                    phase: 'none',
                    segmentIndex: -1,
                    readyAt: 0,
                    direction: 0,
                    startY: 0,
                    endY: 0,
                    lateralPx: 0,
                    prepStartedAt: 0,
                    runupDir: 1,
                    runupTraveled: 0,
                    jumpFacing: 'right',
                },
            },
            yarn: {x: 80, y: 102, vx: 0, vy: 0, speed: 66, plan: null},
            yarnRebound: {until: 0, vx: 0, vy: 0, lastHitAt: 0},
            assets: {urls: {}, frames: {}, ready: false},
            anim: {name: 'idle', frameCursor: 0, accMs: 0, lastMs: 0, holdUntil: 0},
            idleStillMs: 0,
            turn: {
                active: false,
                target: 'right',
                startedAt: 0,
            },
            frameBoundsFresh: false,
        };

        function refreshBounds(force) {
            if (!force && state.frameBoundsFresh) return state.bounds;
            state.bounds = panel.getBoundingClientRect();
            state.frameBoundsFresh = true;
            return state.bounds;
        }

        function getAnchorSourceElement(anchorId) {
            const el = anchorId ? document.getElementById(anchorId) : null;
            if (!el) return null;
            if (el.classList.contains('status-card')) return el;
            const card = el.closest('.status-card');
            if (card) return card;
            return el;
        }

        function clampEntity(entity) {
            const b = refreshBounds();
            entity.x = clamp(entity.x, 8, Math.max(8, b.width - 8));
            entity.y = clamp(entity.y, 10, Math.max(10, b.height - 10));
        }

        function applyDeltaToEntity(entity, dx, dy) {
            entity.x += dx;
            entity.y += dy;
            if (entity.plan && entity.plan.points) {
                entity.plan.points = entity.plan.points.map((p) => ({x: p.x + dx, y: p.y + dy}));
            }
            clampEntity(entity);
        }

        function ensureNavBlocksLayer() {
            if (state.navBlocksLayer && state.navBlocksLayer.isConnected) return state.navBlocksLayer;
            let layer = document.getElementById('hero-nav-blocks');
            if (!layer) {
                layer = document.createElement('div');
                layer.id = 'hero-nav-blocks';
                layer.className = 'hero-nav-blocks';
                layer.setAttribute('aria-hidden', 'true');
                playground.prepend(layer);
            }
            state.navBlocksLayer = layer;
            return layer;
        }

        function ensureTopBounceElement() {
            if (state.topBounceEl && state.topBounceEl.isConnected) return state.topBounceEl;
            let el = document.getElementById('hero-top-bounce-block');
            if (!el) {
                el = document.createElement('div');
                el.id = 'hero-top-bounce-block';
                el.className = 'hero-top-bounce-block';
                el.setAttribute('aria-hidden', 'true');
                playground.prepend(el);
            }
            state.topBounceEl = el;
            return el;
        }

        function setCatBlockLock(blockId, offsetX, offsetY) {
            if (!blockId) {
                state.catBlockLock = null;
                return;
            }
            const center = state.navBlockCenters.get(blockId);
            if (!center) {
                state.catBlockLock = null;
                return;
            }
            if (state.catBlockLock && state.catBlockLock.id === blockId && offsetX == null && offsetY == null) {
                return;
            }
            state.catBlockLock = {
                id: blockId,
                offsetX: offsetX == null ? state.cat.x - center.x : offsetX,
                offsetY: offsetY == null ? state.cat.y - center.y : offsetY,
            };
        }

        function syncNavBlocks() {
            const layer = ensureNavBlocksLayer();
            const topBounceEl = ensureTopBounceElement();
            const b = refreshBounds();
            const prevCenters = state.navBlockCenters;
            const nextCenters = new Map();
            const nextRects = new Map();
            const seen = new Set();
            let topOutRect = null;

            for (const anchorId of NAV_ANCHOR_IDS) {
                const source = getAnchorSourceElement(anchorId);
                if (!source) continue;
                const r = source.getBoundingClientRect();
                if (r.width < 4 || r.height < 4) continue;
                const rect = {
                    x: r.left - b.left,
                    y: r.top - b.top,
                    w: r.width,
                    h: r.height,
                };
                nextRects.set(anchorId, rect);
                nextCenters.set(anchorId, {x: rect.x + rect.w * 0.5, y: rect.y + rect.h * 0.5});
                seen.add(anchorId);
                if (anchorId === 'top-out') topOutRect = rect;

                let blockEl = layer.querySelector(`[data-block-id="${anchorId}"]`);
                if (!blockEl) {
                    blockEl = document.createElement('div');
                    blockEl.className = 'hero-nav-block';
                    blockEl.dataset.blockId = anchorId;
                    layer.appendChild(blockEl);
                }
                blockEl.style.left = `${rect.x.toFixed(2)}px`;
                blockEl.style.top = `${rect.y.toFixed(2)}px`;
                blockEl.style.width = `${rect.w.toFixed(2)}px`;
                blockEl.style.height = `${rect.h.toFixed(2)}px`;
            }

            for (const child of Array.from(layer.children)) {
                const id = child.dataset.blockId;
                if (!seen.has(id)) child.remove();
            }

            state.navBlocks = nextRects;
            state.navBlockCenters = nextCenters;

            if (topOutRect) {
                const bw = Math.max(28, topOutRect.w * 0.58);
                const bh = Math.max(14, topOutRect.h * 0.46);
                const bx = topOutRect.x + (topOutRect.w - bw) * 0.5;
                const by = topOutRect.y + topOutRect.h * 0.08;
                state.topBounceRect = {x: bx, y: by, w: bw, h: bh};
                topBounceEl.style.left = `${bx.toFixed(2)}px`;
                topBounceEl.style.top = `${by.toFixed(2)}px`;
                topBounceEl.style.width = `${bw.toFixed(2)}px`;
                topBounceEl.style.height = `${bh.toFixed(2)}px`;
                topBounceEl.style.display = '';
            } else {
                state.topBounceRect = null;
                topBounceEl.style.display = 'none';
            }

            if (state.catBlockLock) {
                const prev = prevCenters.get(state.catBlockLock.id);
                const next = nextCenters.get(state.catBlockLock.id);
                if (prev && next) {
                    const dx = next.x - prev.x;
                    const dy = next.y - prev.y;
                    if (Math.abs(dx) > 0.01 || Math.abs(dy) > 0.01) {
                        applyDeltaToEntity(state.cat, dx, dy);
                    }
                    const lockTargetX = next.x + state.catBlockLock.offsetX;
                    const lockTargetY = next.y + state.catBlockLock.offsetY;
                    applyDeltaToEntity(state.cat, lockTargetX - state.cat.x, lockTargetY - state.cat.y);
                }
            }
        }

        let navSyncQueued = false;

        function scheduleNavSync() {
            if (navSyncQueued) return;
            navSyncQueued = true;
            requestAnimationFrame(() => {
                navSyncQueued = false;
                syncNavBlocks();
            });
        }

        function installNavObservers() {
            if (state.navResizeObserver) state.navResizeObserver.disconnect();
            if (state.navMutationObserver) state.navMutationObserver.disconnect();
            const observed = new Set();
            const sources = NAV_ANCHOR_IDS.map((id) => getAnchorSourceElement(id)).filter(Boolean);
            if (typeof ResizeObserver !== 'undefined') {
                const ro = new ResizeObserver(() => scheduleNavSync());
                ro.observe(panel);
                for (const src of sources) {
                    if (observed.has(src)) continue;
                    observed.add(src);
                    ro.observe(src);
                }
                state.navResizeObserver = ro;
            }
            if (typeof MutationObserver !== 'undefined') {
                const mo = new MutationObserver(() => scheduleNavSync());
                for (const src of sources) {
                    if (!src || src.id === 'hero-nap') continue;
                    mo.observe(src, {childList: true, subtree: true, characterData: true});
                }
                state.navMutationObserver = mo;
            }
        }

        function toPoint(anchorId, ox, oy) {
            const b = refreshBounds();
            const center = anchorId ? state.navBlockCenters.get(anchorId) : null;
            if (center) {
                return {
                    x: clamp(center.x, 12, Math.max(12, b.width - 12)),
                    y: clamp(center.y, 18, Math.max(18, b.height - 12)),
                };
            }
            const source = getAnchorSourceElement(anchorId);
            if (!source) {
                return {
                    x: clamp(50 + Math.random() * (b.width - 100), 16, Math.max(16, b.width - 40)),
                    y: clamp(44 + Math.random() * (b.height - 88), 24, Math.max(24, b.height - 30)),
                };
            }
            const r = source.getBoundingClientRect();
            const x = r.left - b.left + r.width * (ox == null ? 0.5 : ox);
            const y = r.top - b.top + r.height * (oy == null ? 0.72 : oy);
            return {
                x: clamp(x, 12, Math.max(12, b.width - 12)),
                y: clamp(y, 18, Math.max(18, b.height - 12)),
            };
        }

        function simplifyPath(points) {
            if (!points || points.length < 3) return points || [];
            const out = [points[0]];
            for (let i = 1; i < points.length - 1; i += 1) {
                const a = out[out.length - 1];
                const b = points[i];
                const c = points[i + 1];
                const abx = b.x - a.x;
                const aby = b.y - a.y;
                const bcx = c.x - b.x;
                const bcy = c.y - b.y;
                if (abx * bcy !== aby * bcx) out.push(b);
            }
            out.push(points[points.length - 1]);
            return out;
        }

        function routeBetween(mesh, a, b) {
            void mesh;
            return simplifyPath([{x: a.x, y: a.y}, {x: b.x, y: b.y}]);
        }

        function routeVia(mesh, points) {
            void mesh;
            if (!points || !points.length) return [];
            return simplifyPath(points.map((p) => ({x: p.x, y: p.y})));
        }

        function resetJumpState(entity) {
            if (!entity.jumpState) {
                entity.jumpState = {
                    phase: 'none',
                    segmentIndex: -1,
                    readyAt: 0,
                    direction: 0,
                    startY: 0,
                    endY: 0,
                    lateralPx: 0,
                    prepStartedAt: 0,
                    runupDir: 1,
                    runupTraveled: 0,
                    jumpFacing: 'right',
                };
                return;
            }
            entity.jumpState.phase = 'none';
            entity.jumpState.segmentIndex = -1;
            entity.jumpState.readyAt = 0;
            entity.jumpState.direction = 0;
            entity.jumpState.startY = 0;
            entity.jumpState.endY = 0;
            entity.jumpState.lateralPx = 0;
            entity.jumpState.prepStartedAt = 0;
            entity.jumpState.runupDir = 1;
            entity.jumpState.runupTraveled = 0;
            entity.jumpState.jumpFacing = 'right';
        }

        function normalizeCatJumpPath(points) {
            if (!points || points.length < 2) return points || [];
            const out = [{x: points[0].x, y: points[0].y}];
            for (let i = 1; i < points.length; i += 1) {
                const next = {x: points[i].x, y: points[i].y};
                let prev = out[out.length - 1];
                let dx = next.x - prev.x;
                let dy = next.y - prev.y;

                // Cat never climbs/falls through linear diagonal drift:
                // split diagonal motion into horizontal run and vertical jump segment.
                if (Math.abs(dx) >= 0.001 && Math.abs(dy) >= 0.001) {
                    out.push({x: next.x, y: prev.y});
                    prev = out[out.length - 1];
                    dx = next.x - prev.x;
                    dy = next.y - prev.y;
                }

                // Upward jump is capped to two cat heights; split long climbs into multiple jumps.
                if (Math.abs(dx) < 0.001 && dy < -MAX_UP_JUMP_PX) {
                    const steps = Math.ceil(Math.abs(dy) / MAX_UP_JUMP_PX);
                    for (let step = 1; step < steps; step += 1) {
                        out.push({
                            x: prev.x,
                            y: prev.y + (dy * step) / steps,
                        });
                    }
                } else if (Math.abs(dx) < 0.001 && dy > MAX_DOWN_JUMP_PX) {
                    // Long descents are chunked into multiple jump segments so it becomes walk/runup + jump cycles.
                    const steps = Math.ceil(Math.abs(dy) / MAX_DOWN_JUMP_PX);
                    for (let step = 1; step < steps; step += 1) {
                        out.push({
                            x: prev.x,
                            y: prev.y + (dy * step) / steps,
                        });
                    }
                }

                const last = out[out.length - 1];
                if (Math.abs(last.x - next.x) >= 0.001 || Math.abs(last.y - next.y) >= 0.001) {
                    out.push({x: next.x, y: next.y});
                }
            }
            return out;
        }

        function setPlan(entity, points, speed) {
            const raw = Array.isArray(points) ? points : [];
            const safe = raw.map((p) => ({x: Number(p.x), y: Number(p.y)}));
            if (!safe.length) {
                entity.plan = null;
                resetJumpState(entity);
                return;
            }
            entity.speed = speed;
            if (entity.gravityBias == null) entity.gravityBias = 0;
            const normalized = entity === state.cat ? normalizeCatJumpPath(safe) : safe;
            entity.plan = {points: normalized, index: 0};
            resetJumpState(entity);
        }

        function remainingPlanDistance(entity) {
            if (!entity.plan || entity.plan.points.length < 2) return 0;
            let d = 0;
            for (let i = entity.plan.index; i < entity.plan.points.length - 1; i += 1) {
                const a = i === entity.plan.index ? {x: entity.x, y: entity.y} : entity.plan.points[i];
                const b = entity.plan.points[i + 1];
                d += dist(a, b);
            }
            return d;
        }

        function isPlanDone(entity) {
            if (!entity.plan || !entity.plan.points.length) return true;
            return entity.plan.index >= entity.plan.points.length - 1;
        }

        function facingToDir(facing) {
            return facing === 'left' ? -1 : 1;
        }

        function dirToFacing(dir, fallback) {
            if (dir < 0) return 'left';
            if (dir > 0) return 'right';
            return fallback || 'right';
        }

        function beginFacingTurn(targetFacing, now) {
            if (targetFacing !== 'left' && targetFacing !== 'right') return;
            if (state.currentProjection === targetFacing && !state.turn.active) return;
            state.turn.active = true;
            state.turn.target = targetFacing;
            state.turn.startedAt = now;
        }

        function completeFacingTurnIfReady(now, catIsStill) {
            if (!state.turn.active) return false;
            if (!catIsStill) return true;
            if (now - state.turn.startedAt < FACING_TURN_IDLE_MS) return true;
            state.currentProjection = state.turn.target;
            state.turn.active = false;
            return false;
        }

        function stopFacingTurn() {
            state.turn.active = false;
            state.turn.target = state.currentProjection || 'right';
            state.turn.startedAt = 0;
        }

        function pickJumpLateral(entity, dir) {
            const absArc = dir < 0 ? UP_JUMP_SIDE_ARC_PX : DOWN_JUMP_SIDE_ARC_PX;
            const b = refreshBounds();
            const roomLeft = entity.x - 10;
            const roomRight = b.width - entity.x - 10;
            const desiredFacing = state.currentProjection === 'left' ? 'left' : 'right';
            const desiredDir = facingToDir(desiredFacing);
            const room = desiredDir < 0 ? roomLeft : roomRight;
            const maxArc = Math.max(4, room * 0.9);
            const arc = clamp(absArc, 4, maxArc);
            return desiredDir * arc;
        }

        function applyRunup(entity, js, now, dt) {
            const b = refreshBounds();
            const elapsedS = Math.max(0, (now - (js.prepStartedAt || now)) / 1000);
            const runSpeed = clamp(
                JUMP_RUNUP_MIN_SPEED_PX_S + JUMP_RUNUP_ACCEL_PX_S2 * elapsedS,
                JUMP_RUNUP_MIN_SPEED_PX_S,
                JUMP_RUNUP_MAX_SPEED_PX_S
            );
            const left = Math.max(0, JUMP_RUNUP_DISTANCE_PX - (js.runupTraveled || 0));
            const step = Math.min(left, runSpeed * dt);
            if (step > 0) {
                entity.x += js.runupDir * step;
                entity.x = clamp(entity.x, 8, Math.max(8, b.width - 8));
                js.runupTraveled = (js.runupTraveled || 0) + Math.abs(step);
            }
            return runSpeed;
        }

        function advanceEntity(entity, dt, motionMode, now, options) {
            const opts = options || {};
            const move = {
                preparing: false,
                jumping: false,
                jumpDirection: 0,
                jumpOffsetX: 0,
                jumpFacing: null,
                prepSpeed: 0,
            };
            const startX = entity.x;
            const startY = entity.y;
            if (!entity.plan || entity.plan.points.length < 2) {
                entity.vx = 0;
                entity.vy = 0;
                if (entity.gravityBias != null) {
                    entity.gravityBias *= Math.max(0, 1 - dt * 8);
                }
                resetJumpState(entity);
                return move;
            }

            let effectiveMotionMode = motionMode;
            const js = entity.jumpState || {
                phase: 'none',
                segmentIndex: -1,
                readyAt: 0,
                direction: 0,
                startY: 0,
                endY: 0,
                lateralPx: 0,
                prepStartedAt: 0,
                runupDir: 1,
                runupTraveled: 0,
                jumpFacing: 'right',
            };
            entity.jumpState = js;
            const nextPoint = entity.plan.points[Math.min(entity.plan.index + 1, entity.plan.points.length - 1)];
            const nextDx = nextPoint.x - entity.x;
            const nextDy = nextPoint.y - entity.y;
            const verticalSegment = Math.abs(nextDx) < 0.001 && Math.abs(nextDy) > 0.001;
            if (opts.verticalJumpOnly && verticalSegment) {
                const segIndex = entity.plan.index;
                const dir = nextDy >= 0 ? 1 : -1;
                if (js.segmentIndex !== segIndex || js.direction !== dir || js.phase === 'none') {
                    js.phase = 'prep';
                    js.segmentIndex = segIndex;
                    js.readyAt = now + JUMP_PREP_MS;
                    js.direction = dir;
                    js.startY = entity.y;
                    js.endY = nextPoint.y;
                    js.lateralPx = pickJumpLateral(entity, dir);
                    js.prepStartedAt = now;
                    js.runupDir = js.lateralPx >= 0 ? 1 : -1;
                    js.runupTraveled = 0;
                    js.jumpFacing = js.runupDir >= 0 ? 'right' : 'left';
                }
                move.jumpDirection = js.direction;
                move.jumpFacing = js.jumpFacing;
                if (js.phase === 'prep') {
                    move.prepSpeed = applyRunup(entity, js, now, dt);
                    const prepReady = now >= js.readyAt;
                    const runupReady = (js.runupTraveled || 0) >= JUMP_RUNUP_DISTANCE_PX * 0.92;
                    if (!(prepReady && runupReady)) {
                        entity.vx = entity.x - startX;
                        entity.vy = entity.y - startY;
                        move.preparing = true;
                        return move;
                    }
                    const dxAir = nextPoint.x - entity.x;
                    if (Math.abs(dxAir) > 0.5) {
                        js.jumpFacing = dxAir >= 0 ? 'right' : 'left';
                    }
                    js.phase = 'air';
                }
                if (js.phase === 'air') {
                    move.jumping = true;
                    effectiveMotionMode = 'jump';
                }
            } else if (js.phase !== 'none') {
                resetJumpState(entity);
            }

            let baseSpeed = entity.speed;
            if (effectiveMotionMode === 'jump') {
                const next = entity.plan.points[Math.min(entity.plan.index + 1, entity.plan.points.length - 1)];
                const dx = next.x - entity.x;
                const dy = next.y - entity.y;
                const d = Math.hypot(dx, dy) || 1;
                const verticalRatio = dy / d; // +down, -up
                const gravityScale = js.direction > 0 ? 1.3 : 1.0;
                entity.gravityBias = (entity.gravityBias || 0) + JUMP_GRAVITY_PX_S2 * gravityScale * verticalRatio * dt;
                const maxExtra = entity.speed * (JUMP_MAX_SPEED_MULT - 1);
                entity.gravityBias = clamp(entity.gravityBias, -entity.speed + JUMP_MIN_SPEED_PX_S * 0.86, maxExtra);
                baseSpeed = clamp(entity.speed + entity.gravityBias, JUMP_MIN_SPEED_PX_S, entity.speed * JUMP_MAX_SPEED_MULT);
                if (js.direction > 0) {
                    // Falling should accelerate, not crawl.
                    baseSpeed = Math.max(baseSpeed, entity.speed * 0.95);
                }
            } else if (entity.gravityBias != null) {
                entity.gravityBias *= Math.max(0, 1 - dt * 9);
                baseSpeed = Math.max(JUMP_MIN_SPEED_PX_S * 0.75, entity.speed + entity.gravityBias);
            }

            let remaining = baseSpeed * dt;
            while (remaining > 0 && entity.plan.index < entity.plan.points.length - 1) {
                const next = entity.plan.points[entity.plan.index + 1];
                const dx = next.x - entity.x;
                const dy = next.y - entity.y;
                const d = Math.hypot(dx, dy);
                if (d < 0.0001) {
                    entity.plan.index += 1;
                    continue;
                }
                const step = Math.min(remaining, d);
                entity.x += (dx / d) * step;
                entity.y += (dy / d) * step;
                remaining -= step;
                if (step >= d - 0.0001) {
                    entity.plan.index += 1;
                    if (entity.jumpState && entity.jumpState.segmentIndex < entity.plan.index) {
                        resetJumpState(entity);
                    }
                }
            }
            entity.vx = entity.x - startX;
            entity.vy = entity.y - startY;
            if (move.jumping && entity.jumpState) {
                const span = Math.max(1, Math.abs(entity.jumpState.endY - entity.jumpState.startY));
                const progress = clamp(
                    Math.abs((entity.y - entity.jumpState.startY) / (entity.jumpState.endY - entity.jumpState.startY || 1)),
                    0,
                    1
                );
                if (span > 0.001) {
                    if (entity.jumpState.direction < 0) {
                        move.jumpOffsetX = entity.jumpState.lateralPx * Math.sin(Math.PI * progress);
                    } else {
                        // Downward jump: always drifts in movement direction, but returns to 0 offset at landing.
                        const forwardWeight = 0.55 + 0.45 * progress;
                        move.jumpOffsetX = entity.jumpState.lateralPx * Math.sin(Math.PI * progress) * forwardWeight;
                    }
                }
                move.jumpFacing = entity.jumpState.jumpFacing;
            }
            return move;
        }

        function resetCatPounce() {
            state.catPounce.phase = 'none';
            state.catPounce.readyAt = 0;
            state.catPounce.startAt = 0;
            state.catPounce.airMs = YARN_POUNCE_AIR_MS;
            state.catPounce.targetDx = 0;
            state.catPounce.peakY = 0;
            state.catPounce.prepStartedAt = 0;
            state.catPounce.runupDir = 1;
            state.catPounce.runupTraveled = 0;
            state.catPounce.facing = state.currentProjection || 'right';
        }

        function tickCatPounce(now, dt, allowTrigger) {
            const p = state.catPounce;
            const makeProjection = () => (p.targetDx >= 0 ? 'right' : 'left');
            const none = {
                active: false,
                preparing: false,
                jumping: false,
                rising: false,
                offsetX: 0,
                offsetY: 0,
                projection: null,
                prepSpeed: 0,
            };

            if (p.phase === 'none') {
                if (!allowTrigger || now < p.cooldownUntil) return none;
                const dx = state.yarn.x - state.cat.x;
                const dy = state.yarn.y - state.cat.y;
                const d = Math.hypot(dx, dy);
                if (dy >= -YARN_POUNCE_MIN_ABOVE_PX) return none;
                if (Math.abs(dy) > MAX_UP_JUMP_PX) return none;
                if (Math.abs(dx) > YARN_POUNCE_MAX_DX_PX) return none;
                if (d > YARN_POUNCE_MAX_DISTANCE_PX) return none;
                p.phase = 'prep';
                p.readyAt = now + JUMP_PREP_MS;
                p.targetDx = clamp(dx, -YARN_POUNCE_MAX_DX_PX, YARN_POUNCE_MAX_DX_PX);
                p.peakY = clamp(Math.abs(dy) + 8, 24, MAX_UP_JUMP_PX);
                p.airMs = YARN_POUNCE_AIR_MS;
                p.prepStartedAt = now;
                p.runupDir = p.targetDx >= 0 ? 1 : -1;
                p.runupTraveled = 0;
                p.facing = p.runupDir >= 0 ? 'right' : 'left';
            }

            if (p.phase === 'prep') {
                const dx = state.yarn.x - state.cat.x;
                const dy = state.yarn.y - state.cat.y;
                if (dy >= -YARN_POUNCE_MIN_ABOVE_PX || Math.abs(dx) > YARN_POUNCE_MAX_DX_PX * 1.2) {
                    p.cooldownUntil = now + 500;
                    resetCatPounce();
                    return none;
                }
                p.targetDx = clamp(dx, -YARN_POUNCE_MAX_DX_PX, YARN_POUNCE_MAX_DX_PX);
                p.peakY = clamp(Math.abs(dy) + 8, 24, MAX_UP_JUMP_PX);
                const elapsedS = Math.max(0, (now - (p.prepStartedAt || now)) / 1000);
                const runSpeed = clamp(
                    JUMP_RUNUP_MIN_SPEED_PX_S + JUMP_RUNUP_ACCEL_PX_S2 * elapsedS,
                    JUMP_RUNUP_MIN_SPEED_PX_S,
                    JUMP_RUNUP_MAX_SPEED_PX_S
                );
                const runLeft = Math.max(0, JUMP_RUNUP_DISTANCE_PX - (p.runupTraveled || 0));
                const runStep = Math.min(runLeft, runSpeed * Math.max(0, dt));
                if (runStep > 0) {
                    const oldX = state.cat.x;
                    state.cat.x += p.runupDir * runStep;
                    clampEntity(state.cat);
                    p.runupTraveled = (p.runupTraveled || 0) + Math.abs(state.cat.x - oldX);
                }
                if (now < p.readyAt || (p.runupTraveled || 0) < JUMP_RUNUP_DISTANCE_PX * 0.92) {
                    state.cat.vx = runStep * p.runupDir;
                    state.cat.vy = 0;
                    return {
                        active: true,
                        preparing: true,
                        jumping: false,
                        rising: false,
                        offsetX: 0,
                        offsetY: 0,
                        projection: p.facing || makeProjection(),
                        prepSpeed: runSpeed,
                    };
                }
                p.phase = 'air';
                p.startAt = now;
            }

            if (p.phase === 'air') {
                const t = clamp((now - p.startAt) / Math.max(1, p.airMs), 0, 1);
                const wave = Math.sin(Math.PI * t);
                const offsetX = p.targetDx * wave;
                const offsetY = -p.peakY * wave;
                if (t >= 1) {
                    p.cooldownUntil = now + YARN_POUNCE_COOLDOWN_MS + Math.random() * 450;
                    resetCatPounce();
                    return none;
                }
                return {
                    active: true,
                    preparing: false,
                    jumping: true,
                    rising: t < 0.5,
                    offsetX,
                    offsetY,
                    projection: p.facing || makeProjection(),
                };
            }

            return none;
        }

        function getHuntMetrics() {
            const dx = state.yarn.x - state.cat.x;
            const dy = state.yarn.y - state.cat.y;
            return {
                dx,
                dy,
                abs_dx: Math.abs(dx),
                abs_dy: Math.abs(dy),
                distance: Math.hypot(dx, dy),
            };
        }

        function matchesHuntWhen(metrics, when) {
            if (!when || typeof when !== 'object') return true;
            if (when.distance_lte != null && metrics.distance > Number(when.distance_lte)) return false;
            if (when.distance_gte != null && metrics.distance < Number(when.distance_gte)) return false;
            if (when.abs_dx_lte != null && metrics.abs_dx > Number(when.abs_dx_lte)) return false;
            if (when.abs_dx_gte != null && metrics.abs_dx < Number(when.abs_dx_gte)) return false;
            if (when.abs_dy_lte != null && metrics.abs_dy > Number(when.abs_dy_lte)) return false;
            if (when.abs_dy_gte != null && metrics.abs_dy < Number(when.abs_dy_gte)) return false;
            if (when.dy_lte != null && metrics.dy > Number(when.dy_lte)) return false;
            if (when.dy_gte != null && metrics.dy < Number(when.dy_gte)) return false;
            if (when.dx_lte != null && metrics.dx > Number(when.dx_lte)) return false;
            if (when.dx_gte != null && metrics.dx < Number(when.dx_gte)) return false;
            return true;
        }

        function resetHuntState(now) {
            state.hunt.modeId = null;
            state.hunt.enteredAt = now || 0;
            state.hunt.armUntil = now || 0;
            state.hunt.nextRepathAt = now || 0;
            state.hunt.lastEvalAt = 0;
        }

        function selectHuntMode(now, scenarioType) {
            if (!huntModes.length || !huntEnabledScenarioTypes.has(scenarioType)) return {
                mode: null,
                metrics: getHuntMetrics()
            };
            const metrics = getHuntMetrics();
            const current = state.hunt.modeId ? huntModeById.get(state.hunt.modeId) : null;
            const currentMatches = current ? matchesHuntWhen(metrics, current.when) : false;
            const holdMs = Number((current && current.hold_ms) || huntDefaults.mode_hold_ms || 0);
            const inHold = current && currentMatches && now - state.hunt.enteredAt < holdMs;
            if (inHold) return {mode: current, metrics};

            const canEval = state.hunt.lastEvalAt === 0 || now - state.hunt.lastEvalAt >= Number(huntDefaults.decision_interval_ms || 0);
            if (!canEval && current && currentMatches) return {mode: current, metrics};
            state.hunt.lastEvalAt = now;

            let picked = null;
            for (const mode of huntModes) {
                if (!matchesHuntWhen(metrics, mode.when)) continue;
                picked = mode;
                break;
            }
            if (!picked) {
                state.hunt.modeId = null;
                return {mode: null, metrics};
            }
            if (picked.id !== state.hunt.modeId) {
                state.hunt.modeId = picked.id;
                state.hunt.enteredAt = now;
                const waitMs = Number((picked.action && picked.action.wait_ms) ?? picked.wait_ms ?? huntDefaults.wait_ms ?? 0);
                state.hunt.armUntil = now + Math.max(0, waitMs);
                state.hunt.nextRepathAt = now;
            }
            return {mode: picked, metrics};
        }

        function applyHuntMode(rt, now) {
            const selected = selectHuntMode(now, rt.scenario.type);
            const mode = selected.mode;
            const metrics = selected.metrics;
            if (!mode) return null;
            const action = mode.action || {};
            const type = String(action.type || '');
            const armed = now >= state.hunt.armUntil;
            const out = {
                freezeCat: false,
                forcePounce: false,
                posture: 'idle',
                anim: 'look',
                projection: metrics.dx >= 0 ? 'right' : 'left',
            };

            const repathMinTarget = Number(huntDefaults.repath_min_target_delta_px || 30);
            const repathMinRemaining = Number(huntDefaults.repath_min_remaining_px || 32);

            const repathTowardsTrailing = (distancePx, lateralPx, speedMult, repathMs) => {
                const p = trailingTarget(Number(distancePx || 96), Number(lateralPx || 20));
                const speed = rt.speeds.cat * Number(speedMult || 1);
                if (now >= state.hunt.nextRepathAt) {
                    maybeRepathCatTo(p, speed, now, repathMinTarget, repathMinRemaining);
                    state.hunt.nextRepathAt = now + Number(repathMs || 260);
                }
            };

            if (type === 'ignore_far') {
                out.freezeCat = true;
                out.posture = 'idle';
                out.anim = 'look';
                return out;
            }
            if (type === 'slow_stalk') {
                out.posture = 'stalk';
                out.anim = 'stalk';
                repathTowardsTrailing(action.trail_distance, action.trail_lateral, action.speed_mult || 0.78, action.repath_ms || 340);
                return out;
            }
            if (type === 'run_chase') {
                out.posture = 'run';
                out.anim = 'run';
                repathTowardsTrailing(action.trail_distance, action.trail_lateral, action.speed_mult || 1.22, action.repath_ms || 185);
                return out;
            }
            if (type === 'sit_then_run') {
                if (!armed) {
                    out.freezeCat = true;
                    out.posture = 'sit';
                    out.anim = 'look';
                    return out;
                }
                out.posture = 'run';
                out.anim = 'run';
                repathTowardsTrailing(action.trail_distance, action.trail_lateral, action.speed_mult || 1.1, action.repath_ms || 220);
                return out;
            }
            if (type === 'sit_then_pounce') {
                out.freezeCat = true;
                out.posture = 'sit';
                out.anim = 'look';
                if (armed) out.forcePounce = true;
                return out;
            }
            if (type === 'sit_then_drop') {
                if (!armed) {
                    out.freezeCat = true;
                    out.posture = 'sit';
                    out.anim = 'look';
                    return out;
                }
                out.posture = 'run';
                out.anim = 'run';
                if (now >= state.hunt.nextRepathAt) {
                    const dropX = state.cat.x + (metrics.dx >= 0 ? 10 : -10);
                    const dropY = Math.max(state.cat.y + 18, state.yarn.y);
                    maybeRepathCatTo(
                        {x: dropX, y: dropY},
                        rt.speeds.cat * Number(action.speed_mult || 1),
                        now,
                        Math.max(8, repathMinTarget * 0.35),
                        Math.max(8, repathMinRemaining * 0.35)
                    );
                    state.hunt.nextRepathAt = now + Number(action.repath_ms || 360);
                }
                return out;
            }

            // Unknown action type: fallback to a plain run chase.
            out.posture = 'run';
            out.anim = 'run';
            repathTowardsTrailing(92, 20, 1.12, 220);
            return out;
        }

        function currentMouseActive(now) {
            const cutoff = now - 4000;
            while (state.mouseMoves.length && state.mouseMoves[0] < cutoff) state.mouseMoves.shift();
            return state.mouseMoves.length > 20;
        }

        function pickAnchorWaypoint() {
            const ids = [
                'health-value',
                'schema-version-value',
                'routes-count-value',
                'listen-count-value',
                'actions-count-value',
                'datasets-count-value',
                'hero-nap',
            ];
            return toPoint(pick(ids), 0.5, 0.72);
        }

        function chooseScenarioTemplate(now) {
            function weightedPick(pool) {
                if (!pool || !pool.length) return null;
                let total = 0;
                for (const item of pool) total += Math.max(0.01, Number(item.weight || 1));
                let r = Math.random() * total;
                for (const item of pool) {
                    r -= Math.max(0.01, Number(item.weight || 1));
                    if (r <= 0) return item;
                }
                return pool[pool.length - 1] || null;
            }

            function runnable(item) {
                if (!item) return false;
                if (item.type !== 'jump_reachable_block_top') return true;
                return Boolean(pickReachableBlockTopTarget(MAX_UP_JUMP_PX));
            }

            const jumpScenarios = scenariosCalm
                .concat(scenariosActive)
                .filter((x) => x && x.type === 'jump_reachable_block_top' && runnable(x));
            if (jumpScenarios.length && Math.random() < 0.82) {
                const pickedJump = weightedPick(jumpScenarios.filter((x) => x.id !== state.lastScenarioId)) || weightedPick(jumpScenarios);
                if (pickedJump) return pickedJump;
            }

            const preferCalm = currentMouseActive(now);
            let candidate = null;
            if (preferCalm) {
                const pool = Math.random() < 0.82 ? scenariosCalm : scenariosActive;
                candidate =
                    weightedPick(pool.filter((x) => x && x.id !== state.lastScenarioId && runnable(x))) ||
                    weightedPick(pool.filter((x) => runnable(x)));
            } else {
                const pool = Math.random() < 0.72 ? scenariosActive : scenariosCalm;
                candidate =
                    weightedPick(pool.filter((x) => x && x.id !== state.lastScenarioId && runnable(x))) ||
                    weightedPick(pool.filter((x) => runnable(x)));
            }
            if (!candidate) {
                candidate = {
                    id: 'fallback_sleep',
                    type: 'sleep',
                    start_anchor: 'hero-nap',
                    end_anchor: 'hero-nap',
                    duration_ms: 5200
                };
            }
            return candidate;
        }

        function isHuntScenarioType(type) {
            return huntEnabledScenarioTypes.has(type);
        }

        function chooseHuntScenarioTemplate() {
            const pool = scenariosActive.filter((x) => x && isHuntScenarioType(x.type));
            if (!pool.length) return null;
            return pick(pool.filter((x) => x.id !== state.lastScenarioId)) || pick(pool);
        }

        function scenarioMinRuntimeMs(template) {
            const explicit = Number(template.min_runtime_ms || template.min_duration_ms || 0);
            const base = isHuntScenarioType(template.type) ? HUNT_MIN_RUNTIME_MS : SCENE_MIN_RUNTIME_MS;
            return Math.max(base, explicit || 0);
        }

        function pickReachableBlockTopTarget(maxUpPx) {
            const b = refreshBounds();
            const rects = state.navBlocks.size
                ? Array.from(state.navBlocks.entries())
                : NAV_ANCHOR_IDS
                    .map((id) => {
                        const src = getAnchorSourceElement(id);
                        if (!src) return null;
                        const r = src.getBoundingClientRect();
                        return [id, {x: r.left - b.left, y: r.top - b.top, w: r.width, h: r.height}];
                    })
                    .filter(Boolean);

            let best = null;
            let bestScore = Number.POSITIVE_INFINITY;
            for (const [id, rect] of rects) {
                if (!rect || rect.w < 8 || rect.h < 8) continue;
                const topY = clamp(rect.y - 6, 12, Math.max(12, b.height - 12));
                const dy = topY - state.cat.y;
                if (dy >= -8) continue;
                if (Math.abs(dy) > maxUpPx) continue;
                const xs = [rect.x + rect.w * 0.25, rect.x + rect.w * 0.5, rect.x + rect.w * 0.75];
                for (const xRaw of xs) {
                    const x = clamp(xRaw, 12, Math.max(12, b.width - 12));
                    const dx = x - state.cat.x;
                    const d = Math.hypot(dx, dy);
                    if (d > maxUpPx * 1.65) continue;
                    const score = Math.abs(dx) * 0.6 + Math.abs(dy) * 1.1 + d;
                    if (score < bestScore) {
                        bestScore = score;
                        best = {id, x, y: topY};
                    }
                }
            }
            return best;
        }

        function buildJumpToTopPlan(target) {
            if (!target) return null;
            const b = refreshBounds();
            const apexY = clamp(
                Math.min(state.cat.y, target.y) - (HOP_APEX_MIN_PX + Math.random() * (HOP_APEX_MAX_PX - HOP_APEX_MIN_PX)),
                12,
                Math.max(12, b.height - 12)
            );
            return simplifyPath([
                {x: state.cat.x, y: state.cat.y},
                {x: state.cat.x, y: apexY},
                {x: target.x, y: target.y},
            ]);
        }

        function buildStatusCardHopPlan(hopIds, now) {
            const b = refreshBounds();
            const ids = Array.isArray(hopIds) && hopIds.length
                ? hopIds.filter((x) => typeof x === 'string')
                : [
                    'health-value',
                    'schema-version-value',
                    'routes-count-value',
                    'listen-count-value',
                    'actions-count-value',
                    'datasets-count-value',
                ];
            const points = [{x: state.cat.x, y: state.cat.y}];
            let from = {x: state.cat.x, y: state.cat.y};
            for (const id of ids) {
                const t = toPoint(id, 0.5, 0.72);
                const peak = clamp(
                    Math.min(from.y, t.y) - (HOP_APEX_MIN_PX + Math.random() * (HOP_APEX_MAX_PX - HOP_APEX_MIN_PX)),
                    16,
                    Math.max(16, b.height - 12)
                );
                // Vertical segment triggers jump-prep + jump in the cat movement model.
                points.push({x: from.x, y: peak});
                points.push({x: t.x, y: t.y});
                from = t;
            }
            return simplifyPath(points);
        }

        function scenarioSpeed(type) {
            let cat = 88;
            let yarn = 66;
            if (type === 'sleep') {
                cat = 26;
                yarn = 12;
            } else if (type === 'sit_watch') {
                cat = 34;
                yarn = 16;
            } else if (type === 'rub_block') {
                cat = 44;
                yarn = 18;
            } else if (type === 'groom') {
                cat = 42;
                yarn = 16;
            } else if (type === 'yarn_stalk') {
                cat = 92;
                yarn = 70;
            } else if (type === 'run_jump') {
                cat = 118;
                yarn = 92;
            } else if (type === 'pounce_chase') {
                cat = 128;
                yarn = 98;
            } else if (type === 'maze_patrol') {
                cat = 98;
                yarn = 78;
            }
            if (cat > 0) {
                yarn = Math.min(yarn, Math.max(8, Math.floor(cat * huntYarnSpeedRatio)));
            }
            return {cat, yarn};
        }

        function startScenario(template, now, options) {
            const opts = options || {};
            const preservePositions = Boolean(opts.preservePositions);
            const immediateMain = Boolean(opts.immediateMain);
            const b = refreshBounds();
            const totalDuration = Math.max(2200, Number(template.duration_ms || 5000));
            const approachDuration = Math.max(700, Math.min(1800, Math.floor(totalDuration * 0.28)));
            const startPoint = preservePositions
                ? {x: state.yarn.x, y: state.yarn.y}
                : toPoint(template.start_anchor, 0.5, 0.72);
            const endPoint = toPoint(template.end_anchor, 0.5, 0.72);
            const speeds = scenarioSpeed(template.type);

            const extraWaypoints = [];
            if (template.type === 'maze_patrol' || template.type === 'pounce_chase') {
                extraWaypoints.push(pickAnchorWaypoint());
                if (Math.random() < 0.45) extraWaypoints.push(pickAnchorWaypoint());
            }

            // Yarn moves as free vector without cat jump constraints.
            const yarnMainPath = simplifyPath([startPoint, ...extraWaypoints, endPoint]);
            const yarnApproachPath = preservePositions
                ? [{x: state.yarn.x, y: state.yarn.y}]
                : [{x: state.yarn.x, y: state.yarn.y}, {x: startPoint.x, y: startPoint.y}];
            const catApproachGoal = {
                x: clamp(startPoint.x - 90 + Math.random() * 40, 12, Math.max(12, b.width - 12)),
                y: clamp(startPoint.y + 18 + Math.random() * 24, 18, Math.max(18, b.height - 12)),
            };
            const catApproachPath = preservePositions
                ? [{x: state.cat.x, y: state.cat.y}]
                : routeBetween(null, state.cat, catApproachGoal);
            const initialPhase = (immediateMain || template.type === 'status_blocks_hop') ? 'main' : 'approach';
            const jumpTopTarget = template.type === 'jump_reachable_block_top'
                ? pickReachableBlockTopTarget(MAX_UP_JUMP_PX)
                : null;

            if (initialPhase === 'main') {
                setPlan(state.yarn, yarnMainPath, speeds.yarn);
            } else {
                setPlan(state.yarn, yarnApproachPath, speeds.yarn);
            }

            if (template.type === 'status_blocks_hop') {
                const hopPlan = buildStatusCardHopPlan(template.hop_blocks, now);
                setPlan(state.cat, hopPlan, speeds.cat * 1.04);
            } else if (template.type === 'jump_reachable_block_top') {
                const jumpPlan = buildJumpToTopPlan(jumpTopTarget);
                if (jumpPlan && jumpPlan.length > 1) {
                    setPlan(state.cat, jumpPlan, speeds.cat * 1.08);
                    setCatBlockLock(jumpTopTarget.id || null);
                } else {
                    state.cat.plan = null;
                    resetJumpState(state.cat);
                }
            } else if (initialPhase === 'main' && preservePositions) {
                state.cat.plan = null;
                resetJumpState(state.cat);
            } else {
                setPlan(state.cat, catApproachPath, speeds.cat);
            }

            state.catBlockLock = null;
            resetHuntState(now);
            state.nextScenarioSwitchAt = now + scenarioMinRuntimeMs(template);

            state.lastScenarioId = template.id || null;
            state.runtime = {
                scenario: template,
                startedAt: now,
                totalDuration,
                approachDuration,
                phase: initialPhase,
                speeds,
                startAnchorId: template.start_anchor || null,
                endAnchorId: template.end_anchor || null,
                startPoint,
                endPoint,
                yarnMainPath,
                nextCatRepathAt: now + 280,
                nextYarnLoopAt: now + totalDuration * 0.52,
                jumpSeed: Math.random() * Math.PI,
                jumpAmp: template.type === 'run_jump' ? 5.2 : template.type === 'pounce_chase' ? 6.4 : template.type === 'yarn_stalk' ? 2.4 : 0,
                hopBlocks: Array.isArray(template.hop_blocks) ? template.hop_blocks.slice() : null,
                jumpTopTargetId: jumpTopTarget ? jumpTopTarget.id : null,
            };
        }

        function setPose(projection, posture) {
            catEl.classList.remove(
                'projection-left',
                'projection-right',
                'projection-front',
                'projection-back',
                'state-idle',
                'state-walk',
                'state-stalk',
                'state-run',
                'state-jump',
                'state-sleep',
                'state-rub',
                'state-sit',
                'state-groom'
            );
            catEl.classList.add(`projection-${projection || 'right'}`);
            catEl.classList.add(`state-${posture || 'idle'}`);
        }

        function animationHoldMs(name) {
            if (name === 'sleep') return 460;
            if (name === 'sit' || name === 'look') return 280;
            if (name === 'idle_static') return 600;
            if (name === 'jump_up' || name === 'jump_down' || name === 'pounce_up' || name === 'pounce_down') return 140;
            if (name === 'run' || name === 'walk' || name === 'stalk') return 120;
            return 150;
        }

        function animationFpsScale(name, speedPxS) {
            const s = Math.max(0, speedPxS || 0);
            const target =
                name === 'run' ? 120 :
                    name === 'walk' ? 68 :
                        name === 'stalk' ? 52 :
                            name === 'jump_up' || name === 'jump_down' ? 96 :
                                name === 'pounce_up' || name === 'pounce_down' ? 110 :
                                    0;
            if (!target) return 1;
            const raw = s / target;
            return clamp(raw, 0.45, 2.6);
        }

        function updateAnimation(name, now, force, speedPxS) {
            if (!state.assets.ready) return;
            const anim = ANIMS[name] || ANIMS.idle;
            if (state.anim.name !== name) {
                if (!force && now < state.anim.holdUntil) return;
                state.anim.name = name;
                state.anim.frameCursor = 0;
                state.anim.accMs = 0;
                state.anim.lastMs = now;
                state.anim.holdUntil = now + animationHoldMs(name);
                spriteEl.style.backgroundImage = `url('${state.assets.urls[anim.sheet] || state.assets.urls.idle || DEFAULT_SPRITE_URL}')`;
            }
            if (!state.anim.lastMs) state.anim.lastMs = now;
            const dt = clamp(now - state.anim.lastMs, 0, 80);
            state.anim.lastMs = now;
            state.anim.accMs += dt;

            const fpsScale = animationFpsScale(name, speedPxS);
            const frameMs = 1000 / Math.max(1, anim.fps * fpsScale);
            while (state.anim.accMs >= frameMs) {
                state.anim.accMs -= frameMs;
                state.anim.frameCursor = (state.anim.frameCursor + 1) % anim.seq.length;
            }

            const sheetFrames = Math.max(1, state.assets.frames[anim.sheet] || 1);
            const frame = anim.seq[state.anim.frameCursor] % sheetFrames;
            spriteEl.style.backgroundPosition = `${-frame * FRAME_SIZE}px 0px`;
        }

        function projectionFromVelocity(vx, vy, fallback) {
            void vy;
            if (Math.abs(vx) > 0.16) return vx >= 0 ? 'right' : 'left';
            return fallback || 'right';
        }

        function trailingTarget(distancePx, lateralPx) {
            const dir = normalize(state.yarn.vx || 1, state.yarn.vy || 0.1);
            const normal = {x: -dir.y, y: dir.x};
            const jitter = (Math.random() - 0.5) * lateralPx;
            return {
                x: state.yarn.x - dir.x * distancePx + normal.x * jitter,
                y: state.yarn.y - dir.y * distancePx + normal.y * jitter,
            };
        }

        function applyCatYarnInertia(now, dt) {
            const dx = state.yarn.x - state.cat.x;
            const dy = state.yarn.y - state.cat.y;
            const d = Math.hypot(dx, dy);
            if (d > 18) return;
            if (now - state.lastYarnHitAt < 110) return;
            const catSpeed = Math.hypot(state.cat.vx, state.cat.vy) / Math.max(1e-3, dt);
            if (catSpeed < 26) return;
            const dir = Math.hypot(state.cat.vx, state.cat.vy) > 0.001
                ? normalize(state.cat.vx, state.cat.vy)
                : normalize(dx || 1, dy || 0.2);
            const impulse = clamp(catSpeed * dt * 3, 2, 20);
            applyDeltaToEntity(state.yarn, dir.x * impulse, dir.y * impulse);
            state.lastYarnHitAt = now;
        }

        function advanceYarn(now, dt) {
            if (state.yarnRebound && now < state.yarnRebound.until) {
                const b = refreshBounds();
                const dx = state.yarnRebound.vx * dt;
                const dy = state.yarnRebound.vy * dt;
                state.yarn.x = clamp(state.yarn.x + dx, 9, Math.max(9, b.width - 9));
                state.yarn.y = clamp(state.yarn.y + dy, 9, Math.max(9, b.height - 9));
                state.yarn.vx = dx;
                state.yarn.vy = dy;
                return;
            }
            advanceEntity(state.yarn, dt, 'normal', now, null);
        }

        function applyYarnTopOutBounce(now, dt) {
            const rect = state.topBounceRect;
            if (!rect) return;
            if (dt <= 0) return;
            const radius = 9;
            const exLeft = rect.x - radius;
            const exTop = rect.y - radius;
            const exRight = rect.x + rect.w + radius;
            const exBottom = rect.y + rect.h + radius;

            const x = state.yarn.x;
            const y = state.yarn.y;
            if (x < exLeft || x > exRight || y < exTop || y > exBottom) return;
            if (now - state.yarnRebound.lastHitAt < 70) return;

            let vx = state.yarn.vx / Math.max(dt, 1e-3);
            let vy = state.yarn.vy / Math.max(dt, 1e-3);
            if (!Number.isFinite(vx)) vx = 0;
            if (!Number.isFinite(vy)) vy = 0;

            const dLeft = Math.abs(x - exLeft);
            const dRight = Math.abs(exRight - x);
            const dTop = Math.abs(y - exTop);
            const dBottom = Math.abs(exBottom - y);
            const minD = Math.min(dLeft, dRight, dTop, dBottom);
            const eps = 0.02;

            if (minD === dTop) {
                state.yarn.y = exTop - eps;
                vy = -Math.abs(vy || state.yarn.speed);
            } else if (minD === dBottom) {
                state.yarn.y = exBottom + eps;
                vy = Math.abs(vy || state.yarn.speed);
            } else if (minD === dLeft) {
                state.yarn.x = exLeft - eps;
                vx = -Math.abs(vx || state.yarn.speed);
            } else {
                state.yarn.x = exRight + eps;
                vx = Math.abs(vx || state.yarn.speed);
            }

            state.yarnRebound.until = now + 320;
            state.yarnRebound.vx = vx;
            state.yarnRebound.vy = vy;
            state.yarnRebound.lastHitAt = now;
            state.yarn.vx = vx * dt;
            state.yarn.vy = vy * dt;
            clampEntity(state.yarn);
        }

        function repathCatTo(point, speed, now) {
            void now;
            const b = refreshBounds();
            const p = {
                x: clamp(point.x, 12, Math.max(12, b.width - 12)),
                y: clamp(point.y, 12, Math.max(12, b.height - 12)),
            };
            const path = routeBetween(null, state.cat, p);
            setPlan(state.cat, path, speed);
        }

        function maybeRepathCatTo(point, speed, now, minTargetDeltaPx, minPlanRemainingPx) {
            const targetDelta = dist(state.cat, point);
            const remaining = remainingPlanDistance(state.cat);
            if (!isPlanDone(state.cat) && remaining > minPlanRemainingPx && targetDelta < minTargetDeltaPx) {
                return;
            }
            repathCatTo(point, speed, now);
        }

        function loopYarnPathIfNeeded(now) {
            const rt = state.runtime;
            if (!rt) return;
            if (!isPlanDone(state.yarn)) return;
            if (rt.phase !== 'main') return;
            if (now < rt.nextYarnLoopAt) return;
            const reversed = [...rt.yarnMainPath].reverse();
            rt.yarnMainPath = reversed;
            setPlan(
                state.yarn,
                [{x: state.yarn.x, y: state.yarn.y}].concat(reversed.map((p) => ({x: p.x, y: p.y}))),
                rt.speeds.yarn
            );
            rt.nextYarnLoopAt = now + Math.max(1300, rt.totalDuration * 0.45);
        }

        function tickScenario(now, dt) {
            if (!state.runtime) startScenario(chooseScenarioTemplate(now), now);
            const rt = state.runtime;
            const elapsed = now - rt.startedAt;

            if (rt.phase === 'approach') {
                if (elapsed >= rt.approachDuration || (isPlanDone(state.cat) && isPlanDone(state.yarn))) {
                    rt.phase = 'main';
                    setPlan(state.yarn, rt.yarnMainPath, rt.speeds.yarn);
                    if (rt.scenario.type === 'sleep' || rt.scenario.type === 'sit_watch' || rt.scenario.type === 'groom') {
                        setPlan(state.cat, routeBetween(null, state.cat, rt.endPoint), rt.speeds.cat);
                    }
                    rt.nextCatRepathAt = now + 120;
                }
            } else {
                loopYarnPathIfNeeded(now);
            }

            if (rt.phase === 'main' && !isHuntScenarioType(rt.scenario.type) && now >= state.nextScenarioSwitchAt) {
                const m = getHuntMetrics();
                const switchToHunt =
                    m.distance <= SCENE_TO_HUNT_DISTANCE_PX ||
                    (m.dy <= -YARN_POUNCE_MIN_ABOVE_PX && m.abs_dx <= YARN_POUNCE_MAX_DX_PX + 18) ||
                    (m.dy >= 34 && m.abs_dx <= 94);
                if (switchToHunt) {
                    const huntTemplate = chooseHuntScenarioTemplate();
                    if (huntTemplate) {
                        startScenario(huntTemplate, now, {preservePositions: true, immediateMain: true});
                        return;
                    }
                }
            }

            let posture = 'idle';
            let anim = 'idle';
            let jumpOffset = 0;
            let jumpOffsetX = 0;
            let forcedProjection = null;
            let catMotionMode = 'normal';
            let freezeCatByHunt = false;
            let forcePounceFromHunt = false;

            if (rt.phase === 'approach') {
                posture = dist(state.cat, state.yarn) > 90 ? 'run' : 'stalk';
                anim = posture === 'run' ? 'run' : 'stalk';
            } else if (rt.scenario.type === 'sleep') {
                posture = 'sleep';
                anim = 'sleep';
                forcedProjection = 'left';
            } else if (rt.scenario.type === 'sit_watch') {
                posture = 'sit';
                anim = Math.floor(now / 1900) % 2 === 0 ? 'sit' : 'look';
                forcedProjection = rt.scenario.projection === 'back' ? 'back' : 'front';
            } else if (rt.scenario.type === 'rub_block') {
                if (now >= rt.nextCatRepathAt) {
                    const wobble = Math.sin(now / 230) * 10;
                    repathCatTo({x: rt.endPoint.x + wobble, y: rt.endPoint.y + 2}, rt.speeds.cat, now);
                    rt.nextCatRepathAt = now + 360;
                }
                posture = 'rub';
                anim = 'rub';
            } else if (rt.scenario.type === 'groom') {
                if (now >= rt.nextCatRepathAt && isPlanDone(state.cat)) {
                    maybeRepathCatTo({x: rt.endPoint.x - 8, y: rt.endPoint.y + 2}, rt.speeds.cat, now, 16, 20);
                    rt.nextCatRepathAt = now + 720;
                }
                posture = 'groom';
                anim = 'groom';
            } else if (rt.scenario.type === 'status_blocks_hop') {
                if (isPlanDone(state.cat) && now >= rt.nextCatRepathAt) {
                    const hopPlan = buildStatusCardHopPlan(rt.hopBlocks, now);
                    setPlan(state.cat, hopPlan, rt.speeds.cat * 1.04);
                    rt.nextCatRepathAt = now + 520;
                }
                if (isPlanDone(state.cat)) {
                    posture = 'sit';
                    anim = 'look';
                } else {
                    posture = 'jump';
                    anim = state.cat.vy < -0.08 ? 'jump_up' : 'jump_down';
                }
            } else if (rt.scenario.type === 'jump_reachable_block_top') {
                if (isPlanDone(state.cat) && now >= rt.nextCatRepathAt) {
                    const target = pickReachableBlockTopTarget(MAX_UP_JUMP_PX);
                    const plan = buildJumpToTopPlan(target);
                    if (plan && plan.length > 1) {
                        setPlan(state.cat, plan, rt.speeds.cat * 1.08);
                        rt.jumpTopTargetId = target.id || null;
                        setCatBlockLock(rt.jumpTopTargetId || null);
                    }
                    rt.nextCatRepathAt = now + 560;
                }
                if (isPlanDone(state.cat)) {
                    posture = 'sit';
                    anim = 'look';
                } else {
                    posture = 'jump';
                    anim = state.cat.vy < -0.08 ? 'jump_up' : 'jump_down';
                }
            } else if (huntEnabledScenarioTypes.has(rt.scenario.type)) {
                const hunt = applyHuntMode(rt, now);
                if (hunt) {
                    posture = hunt.posture || posture;
                    anim = hunt.anim || anim;
                    forcedProjection = hunt.projection || forcedProjection;
                    freezeCatByHunt = Boolean(hunt.freezeCat);
                    forcePounceFromHunt = Boolean(hunt.forcePounce);
                } else {
                    if (now >= rt.nextCatRepathAt) {
                        maybeRepathCatTo(trailingTarget(108, 24), rt.speeds.cat, now, 34, 36);
                        rt.nextCatRepathAt = now + 280;
                    }
                    posture = 'run';
                    anim = 'run';
                }
            }

            advanceYarn(now, dt);
            let catMove = {preparing: false, jumping: false, jumpDirection: 0, jumpOffsetX: 0};
            const pounceBusy = state.catPounce.phase === 'prep' || state.catPounce.phase === 'air';
            if (freezeCatByHunt && !pounceBusy) {
                state.cat.plan = null;
                resetJumpState(state.cat);
                state.cat.vx = 0;
                state.cat.vy = 0;
                state.cat.gravityBias *= Math.max(0, 1 - dt * 12);
            } else if (pounceBusy) {
                state.cat.vx = 0;
                state.cat.vy = 0;
                state.cat.gravityBias *= Math.max(0, 1 - dt * 12);
            } else {
                catMove = advanceEntity(state.cat, dt, catMotionMode, now, {verticalJumpOnly: true});
            }

            if (catMove.preparing) {
                const prepV = Math.abs(state.cat.vx) / Math.max(dt, 1e-3);
                posture = prepV > 72 ? 'run' : 'walk';
                anim = posture;
                jumpOffset = 0;
                jumpOffsetX = 0;
                forcedProjection = catMove.jumpFacing || forcedProjection;
            } else if (catMove.jumping) {
                posture = 'jump';
                if (forcePounceFromHunt || rt.scenario.type === 'pounce_chase') {
                    anim = catMove.jumpDirection < 0 ? 'pounce_up' : 'pounce_down';
                } else {
                    anim = catMove.jumpDirection < 0 ? 'jump_up' : 'jump_down';
                }
                jumpOffset = 0;
                jumpOffsetX = catMove.jumpOffsetX || 0;
                forcedProjection = catMove.jumpFacing || forcedProjection;
            }

            applyCatYarnInertia(now, dt);
            applyYarnTopOutBounce(now, dt);

            const catMotion = Math.hypot(state.cat.vx, state.cat.vy) / Math.max(dt, 1e-3);
            const catIsStill = isPlanDone(state.cat) && catMotion < IDLE_STILL_SPEED_PX_S;
            if (catIsStill) {
                state.idleStillMs += dt * 1000;
                state.cat.vx = 0;
                state.cat.vy = 0;
                state.cat.gravityBias *= Math.max(0, 1 - dt * 14);
                state.cat.x = Math.round(state.cat.x * 2) / 2;
                state.cat.y = Math.round(state.cat.y * 2) / 2;
                const keepScriptPose = freezeCatByHunt && (posture === 'sit' || posture === 'idle' || posture === 'stalk');
                if (posture !== 'sleep' && !keepScriptPose) {
                    posture = 'idle';
                    anim = state.idleStillMs >= IDLE_FREEZE_AFTER_MS ? 'idle_static' : 'look';
                }
            } else {
                state.idleStillMs = 0;
            }

            if (!catIsStill && STATIC_POSES.has(posture) && catMotion > 10) {
                posture = catMotion > 76 ? 'run' : 'walk';
                anim = posture;
            } else if (!catIsStill && (posture === 'run' || posture === 'walk' || posture === 'stalk') && catMotion < 5 && isPlanDone(state.cat)) {
                posture = 'idle';
                anim = 'idle_static';
            }

            const allowCatPounce =
                forcePounceFromHunt ||
                (
                    posture !== 'sleep' &&
                    catIsStill &&
                    isPlanDone(state.cat) &&
                    !catMove.preparing &&
                    !catMove.jumping
                );
            const pounceMove = tickCatPounce(now, dt, allowCatPounce);
            if (pounceMove.preparing) {
                posture = pounceMove.prepSpeed > 72 ? 'run' : 'walk';
                anim = posture;
                jumpOffset = 0;
                jumpOffsetX = 0;
                forcedProjection = pounceMove.projection || forcedProjection;
            } else if (pounceMove.jumping) {
                posture = 'jump';
                anim = pounceMove.rising ? 'pounce_up' : 'pounce_down';
                jumpOffset = pounceMove.offsetY;
                jumpOffsetX = pounceMove.offsetX;
                forcedProjection = pounceMove.projection || forcedProjection;
            }

            let projection;
            if (forcedProjection) {
                projection = forcedProjection;
            } else if (posture === 'run' || posture === 'walk' || posture === 'stalk') {
                if (Math.abs(state.cat.vx) > 0.06) projection = state.cat.vx >= 0 ? 'right' : 'left';
                else projection = state.currentProjection || 'right';
            } else if (posture === 'idle') {
                const dxToYarn = state.yarn.x - state.cat.x;
                if (Math.abs(dxToYarn) < 2) {
                    projection = state.currentProjection || 'right';
                } else {
                    projection = dxToYarn >= 0 ? 'right' : 'left';
                }
            } else {
                projection = projectionFromVelocity(state.cat.vx, state.cat.vy, state.currentProjection);
            }
            state.currentProjection = projection;

            const lockBlockId = BLOCK_LOCK_POSES.has(posture) ? (rt.endAnchorId || rt.startAnchorId || null) : null;
            if (lockBlockId) {
                setCatBlockLock(lockBlockId);
            } else {
                setCatBlockLock(null);
            }

            setPose(projection, posture);
            updateAnimation(anim, now, catMotion > 24, catMotion);

            catEl.style.transform = `translate(${(state.cat.x + jumpOffsetX).toFixed(1)}px, ${(state.cat.y + jumpOffset).toFixed(1)}px)`;
            yarnEl.style.transform = `translate(${state.yarn.x.toFixed(1)}px, ${state.yarn.y.toFixed(1)}px)`;

            if (elapsed >= rt.totalDuration && now >= state.nextScenarioSwitchAt) {
                const nextScenario = chooseScenarioTemplate(now + 1);
                const preservePositions = isHuntScenarioType(nextScenario.type) || rt.scenario.type === 'jump_reachable_block_top';
                startScenario(nextScenario, now + 1, preservePositions ? {
                    preservePositions: true,
                    immediateMain: true
                } : null);
            }
        }

        async function prepareAssets() {
            for (const sheetName of Object.keys(SHEETS)) {
                const asset = await resolveSheetAsset(sheetName);
                state.assets.urls[sheetName] = asset.url;
                state.assets.frames[sheetName] = asset.frames;
            }
            state.assets.ready = true;
            spriteEl.style.backgroundImage = `url('${state.assets.urls.idle || DEFAULT_SPRITE_URL}')`;
            spriteEl.style.backgroundSize = 'auto 64px';
            spriteEl.style.backgroundPosition = '0 0';
        }

        panel.addEventListener(
            'mousemove',
            () => {
                state.mouseMoves.push(performance.now());
            },
            {passive: true}
        );

        function frame(now) {
            if (!state.lastNow) state.lastNow = now;
            const dt = clamp((now - state.lastNow) / 1000, 0, 0.05);
            state.lastNow = now;
            tickScenario(now, dt);
            requestAnimationFrame(frame);
        }

        prepareAssets().finally(() => {
            syncNavBlocks();
            installNavObservers();
            startScenario(chooseScenarioTemplate(performance.now()), performance.now());
            requestAnimationFrame(frame);
            window.addEventListener(
                'resize',
                () => {
                    scheduleNavSync();
                },
                {passive: true}
            );
        });
    }

    window.initHeroCat = initHeroCat;
})();
