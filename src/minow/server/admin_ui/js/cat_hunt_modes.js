/**
 * Hunt behavior script for hero cat.
 *
 * This file is intentionally "data-first": tune modes here without editing cat.js.
 *
 * Yarn policy:
 * - Average yarn speed is lower than cat speed (`average_speed_ratio_to_cat`).
 * - Yarn is free to move in any direction (no cat-like jump/vertical constraints).
 * - Only extra physics is inertia from cat contact.
 */
(function () {
    window.HERO_CAT_HUNT_MODES = {
        version: 1,
        enabled_scenarios: ['yarn_stalk', 'run_jump', 'pounce_chase', 'maze_patrol'],
        yarn_policy: {
            average_speed_ratio_to_cat: 0.76,
            movement: 'free_vector',
            inertia_from_cat_hit: true,
        },
        defaults: {
            decision_interval_ms: 180,
            mode_hold_ms: 900,
            wait_ms: 1000,
            repath_min_target_delta_px: 30,
            repath_min_remaining_px: 32,
        },
        modes: [
            {
                id: 'stop_if_far',
                priority: 100,
                when: {distance_gte: 290},
                action: {type: 'ignore_far'},
            },
            {
                id: 'sit_watch_jump_if_reachable',
                priority: 95,
                when: {dy_lte: -12, abs_dx_lte: 84, distance_lte: 148},
                action: {
                    type: 'sit_then_pounce',
                    wait_ms: 1000,
                },
            },
            {
                id: 'sit_wait_and_drop_down',
                priority: 90,
                when: {dy_gte: 34, abs_dx_lte: 82, distance_lte: 175},
                action: {
                    type: 'sit_then_drop',
                    wait_ms: 1050,
                    repath_ms: 340,
                    speed_mult: 1.04,
                },
            },
            {
                id: 'sit_watch_then_run',
                priority: 80,
                when: {distance_lte: 180, distance_gte: 96},
                action: {
                    type: 'sit_then_run',
                    wait_ms: 1000,
                    trail_distance: 100,
                    trail_lateral: 22,
                    repath_ms: 210,
                    speed_mult: 1.08,
                },
            },
            {
                id: 'slow_stalk',
                priority: 70,
                when: {distance_lte: 255, distance_gte: 135},
                action: {
                    type: 'slow_stalk',
                    trail_distance: 132,
                    trail_lateral: 30,
                    repath_ms: 330,
                    speed_mult: 0.8,
                },
            },
            {
                id: 'run_chase',
                priority: 60,
                when: {distance_lte: 245},
                action: {
                    type: 'run_chase',
                    trail_distance: 90,
                    trail_lateral: 18,
                    repath_ms: 180,
                    speed_mult: 1.22,
                },
            },
        ],
    };
})();
