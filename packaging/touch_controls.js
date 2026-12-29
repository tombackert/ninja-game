// On-screen controls for phones and tablets: a stick under the left thumb and
// buttons under the right one, drawn over the page, so they stand in the bars
// beside the picture where there are any and cost the game no frame time.
//
// The game says what it needs, __ninjaTouch.show(json), and reads the fingers as
// one more gamepad, __ninjaTouch.pad() (scripts/touch_controls.py, web.tmpl).
// They come with the first touch and go when a key or a real gamepad is used.
//
// The corner button is for the full screen. An iPhone gives a page none
// (https://bugs.webkit.org/show_bug.cgi?id=206854), only an app on its Home Screen
// has no browser bars; there the button explains how to put the game on it.
//
// __ninjaOpen(url) opens the game's links, on every device.
(function initTouchControls() {
    const PAD = { i: 63, id: "Touch controls", m: "standard" }; // TOUCH_NAME in scripts/input_devices.py
    // Places of the buttons: distance of the edge from the right and bottom, and size,
    // in px on a screen 360 px high. Around the place where the thumb rests.
    const PLACES = {
        jump: { right: 18, bottom: 20, size: 86 },
        dash: { right: 114, bottom: 12, size: 70 },
        shoot: { right: 98, bottom: 94, size: 62 },
        star: { right: 22, bottom: 120, size: 60 },
        block: { right: 172, bottom: 76, size: 60 },
    };
    const REACH = 30; // a finger this far beside a button still means it
    const STICK = { left: 26, bottom: 22, size: 112, travel: 34 };
    const CORNER = 44; // pause, fullscreen
    const STICK_SIDE = 0.45; // the left part of the screen is the stick's

    const installed = navigator.standalone === true ||
        Boolean(window.matchMedia && matchMedia("(display-mode: standalone), (display-mode: fullscreen)").matches);
    // The page to put on a Home Screen: it always has the latest version (.github/workflows/pages.yml).
    // itch.io moves the game with every version, so an icon made there stays on the old one.
    const HOME = "https://tombackert.github.io/ninja-game/play/";
    const atHome = window.top === window && location.href.startsWith(HOME);
    const viaHomeScreen = /iPhone|iPod/.test(navigator.userAgent) && !document.fullscreenEnabled && !installed;

    const only = window.matchMedia && matchMedia("(hover: none) and (pointer: coarse)").matches;
    let active = only;
    let shown = { stick: false, buttons: [] };
    let unit = 1;
    let margins = { left: 0, right: 0, bottom: 0 }; // kept clear of notch, round corners and home bar
    let layer, stickZone, buttonZone, ring, knob, full;
    let buttons = []; // {id, index, el, x, y, r}
    const fingers = new Map(); // touch id -> {stick: {x, y}} or {button, loose}
    const pressed = new Set(); // since the game last looked: a tap shorter than a frame counts
    let axes = [0, 0];

    const css = `
        #touch, #touch * { touch-action: none; user-select: none; -webkit-user-select: none;
            -webkit-touch-callout: none; -webkit-tap-highlight-color: transparent; }
        #touch { position: absolute; inset: 0; z-index: 1000; pointer-events: none; overflow: hidden;
            /* (moves nothing: layout() and the game read the notch and the round corners from it) */
            padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left); }
        #touch .zone { position: absolute; top: 0; bottom: 0; pointer-events: auto; }
        #touch .round { position: absolute; box-sizing: border-box; border-radius: 50%;
            background: rgba(10, 15, 28, 0.42); border: 3px solid rgba(118, 226, 255, 0.55);
            display: flex; align-items: center; justify-content: center; }
        #touch .round canvas { width: 46%; height: 46%; image-rendering: pixelated; opacity: 0.9; }
        #touch .round.down { background: rgba(118, 226, 255, 0.5); border-color: #d6f6ff; }
        #touch .corner { pointer-events: auto; border-width: 2px; }
        #touch .ring { opacity: 0.6; }
        #touch .ring.down { opacity: 1; background: rgba(10, 15, 28, 0.42); }
        #touch .knob { position: absolute; width: 46%; height: 46%; border-radius: 50%;
            background: rgba(118, 226, 255, 0.6); }
        #panel { position: fixed; inset: 0; z-index: 1000000; display: flex; flex-direction: column;
            align-items: center; justify-content: center; gap: 14px; padding: 12px;
            background: rgba(10, 15, 28, 0.95); color: #e8f2fa; text-align: center;
            font: 10px/1.8 "Press Start 2P", monospace; }
        #panel h1 { margin: 0; font-size: 14px; font-weight: 400; color: #76e2ff; }
        #panel section { display: flex; flex-direction: column; align-items: center; gap: 14px; }
        #panel ol { margin: 0; padding: 0 0 0 28px; max-width: 520px; text-align: left; }
        #panel li + li { margin-top: 8px; }
        #panel p { margin: 0; max-width: 520px; color: #96afc8; font-size: 8px; }
        #panel div { display: flex; flex-wrap: wrap; justify-content: center; gap: 14px; }
        #panel a, #panel button { padding: 12px 18px; border: 0; background: #76e2ff; color: #0a0f1c;
            font: inherit; text-decoration: none; }
        #panel button { background: #2d3b57; color: #e8f2fa; }
    `;

    function make(tag, name, parent) {
        const el = document.createElement(tag);
        el.className = name;
        parent.appendChild(el);
        return el;
    }

    function drawIcon(el, rows) {
        const icon = make("canvas", "", el);
        icon.width = rows[0].length;
        icon.height = rows.length;
        const g = icon.getContext("2d");
        g.fillStyle = "#f4f6fc";
        rows.forEach((row, y) => [...row].forEach((c, x) => { if (c === "#") g.fillRect(x, y, 1, 1); }));
    }

    const FULLSCREEN = ["####...####", "#.........#", "#.........#", "#.........#", "...........", "...........",
        "...........", "#.........#", "#.........#", "#.........#", "####...####"];

    function build() {
        const style = document.createElement("style");
        style.textContent = css;
        document.head.appendChild(style);
        layer = make("div", "", document.body);
        layer.id = "touch";
        layer.hidden = true;
        stickZone = make("div", "zone", layer);
        Object.assign(stickZone.style, { left: 0, width: `${STICK_SIDE * 100}%` });
        buttonZone = make("div", "zone", layer);
        Object.assign(buttonZone.style, { right: 0, width: `${(1 - STICK_SIDE) * 100}%` });
        ring = make("div", "round ring", layer);
        knob = make("div", "knob", ring);
        full = make("div", "round corner", layer);
        drawIcon(full, FULLSCREEN);
        full.addEventListener("click", goFullscreen);
        for (const name of ["touchstart", "touchmove", "touchend", "touchcancel"]) {
            for (const zone of [stickZone, buttonZone]) zone.addEventListener(name, onTouch, { passive: false });
        }
        // The picture gets its size only when the game starts, long after the page is there
        new ResizeObserver(layout).observe(document.getElementById("canvas"));
    }

    // A panel over the page: its title, a link to a new tab (or null) and the button that closes it.
    function showPanel(title, link, close, parent = document.body) {
        const old = document.getElementById("panel");
        if (old) old.remove();
        const panel = make("div", "", parent);
        panel.id = "panel";
        make("h1", "", panel).textContent = title;
        const body = make("section", "", panel);
        const row = make("div", "", panel);
        if (link) {
            const open = make("a", "", row);
            open.textContent = link.text;
            open.href = link.url;
            open.target = "_blank";
            open.rel = "noopener noreferrer";
            open.addEventListener("click", () => setTimeout(() => panel.remove()));
        }
        const stay = make("button", "", row);
        stay.textContent = close;
        stay.addEventListener("click", () => panel.remove());
        return body;
    }

    // How to get the game onto an iPhone's Home Screen. From anywhere else (itch.io)
    // that takes a tab with the page for it first, where this comes up by itself.
    // Outside of the body it is not turned (landscape.js): it stands as Safari's buttons do.
    function showHomeScreen() {
        const link = atHome ? null : { text: "Open own tab", url: HOME };
        const body = showPanel("Full screen on your iPhone", link, "Play here", document.documentElement);
        const steps = make("ol", "", body);
        for (const step of [
            ...(atHome ? [] : ["Open the game in its own tab"]),
            "Tap Share. No Share button? Tap ... first",
            'Choose "Add to Home Screen"',
            "Start Ninja Game from its new icon",
        ]) make("li", "", steps).textContent = step;
        make("p", "", body).textContent = "Progress is saved separately there, so you start fresh.";
    }

    // Open `url` in a new tab (web_runtime.open_url). The game answers a tap a frame
    // later, and Safari opens a tab only from within one: then the player taps the link itself.
    // On an iPhone's Home Screen it would ask "This site is attempting to open a pop-up window".
    window.__ninjaOpen = function openUrl(url) {
        const tab = navigator.standalone ? null : window.open(url, "_blank");
        if (tab) {
            tab.opener = null;
            return;
        }
        const body = showPanel("Open in a new tab?", { text: "Open", url }, "Cancel");
        make("p", "", body).textContent = new URL(url).hostname;
    };

    function goFullscreen() {
        if (viaHomeScreen) {
            showHomeScreen();
            return;
        }
        if (document.fullscreenElement) {
            document.exitFullscreen();
            return;
        }
        if (!document.fullscreenEnabled) return;
        document.documentElement.requestFullscreen({ navigationUI: "hide" })
            .then(() => screen.orientation && screen.orientation.lock && screen.orientation.lock("landscape"))
            .catch(() => {}); // not every browser lets a page turn the screen
    }

    // --- layout --------------------------------------------------------------

    function put(el, x, y, size) {
        Object.assign(el.style, { left: `${x - size / 2}px`, top: `${y - size / 2}px`, width: `${size}px`, height: `${size}px` });
    }

    function placeRing(x, y) {
        put(ring, x, y, STICK.size * unit);
        const reach = STICK.travel * unit * 0.8;
        knob.style.transform = `translate(${axes[0] * reach}px, ${axes[1] * reach}px)`;
    }

    function safeInsets() {
        if (!layer) return { top: 0, right: 0, bottom: 0, left: 0 };
        const safe = getComputedStyle(layer);
        return {
            top: parseFloat(safe.paddingTop) || 0,
            right: parseFloat(safe.paddingRight) || 0,
            bottom: parseFloat(safe.paddingBottom) || 0,
            left: parseFloat(safe.paddingLeft) || 0,
        };
    }

    // Safe-area insets (top, right, bottom, left) plus viewport size in CSS px,
    // so the game's HUD stays clear of the notch and home bar when filling a phone screen.
    window.__ninjaSafeArea = () => {
        const s = safeInsets();
        return [s.top, s.right, s.bottom, s.left, window.innerWidth, window.innerHeight];
    };

    function restRing() {
        const size = STICK.size * unit;
        placeRing(
            Math.max(STICK.left * unit, margins.left) + size / 2,
            window.innerHeight - margins.bottom - STICK.bottom * unit - size / 2
        );
    }

    function layout() {
        if (!layer) return;
        const w = window.innerWidth, h = window.innerHeight;
        unit = Math.max(0.8, Math.min(1.3, Math.min(w, h) / 360));
        const box = document.getElementById("canvas").getBoundingClientRect();
        const bar = Math.max(0, w - box.right); // beside the picture
        const above = Math.max(0, box.top);
        const corner = CORNER * unit;
        const { top, right, bottom, left } = safeInsets();
        const side = left || right ? 18 : 6; // clear of the round corners of a phone without bars
        const leftPad = Math.max(side, left + 6);
        const rightPad = Math.max(side, right + 6);
        const up = Math.max(side, top + 6);
        const bottomPad = Math.max(0, bottom - 4); // clear of the iPhone home indicator
        const room = corner + side + 6;
        // Keep thumb controls clear of the notch / Dynamic Island and the home bar in every orientation
        margins = { left: leftPad, right: rightPad, bottom: bottomPad };
        const inward = Math.max(0, margins.right - PLACES.jump.right * unit);
        for (const b of buttons) {
            const place = PLACES[b.id];
            const size = place ? place.size * unit : corner;
            b.r = size / 2;
            if (place) {
                b.x = w - inward - place.right * unit - b.r;
                b.y = h - margins.bottom - place.bottom * unit - b.r;
            } else { // top right: in the bar, else under the clock, always clear of the notch
                b.x = w - rightPad - b.r;
                const clearOfHud = bar >= corner + rightPad + 6 || above >= room;
                b.y = b.r + up + (clearOfHud ? 0 : Math.max(0, box.top) + box.height * 0.14);
            }
            put(b.el, b.x, b.y, size);
        }
        if (![...fingers.values()].some((f) => f.stick)) restRing();
        full.hidden = !(document.fullscreenEnabled || viaHomeScreen) || !(bar >= room || above >= room);
        put(full, leftPad + corner / 2, up + corner / 2, corner);
    }

    function refresh() {
        if (!layer) return;
        layer.hidden = !active;
        const play = shown.buttons.length > 0;
        ring.hidden = stickZone.hidden = !shown.stick;
        buttonZone.hidden = !shown.stick; // else a tap beside the buttons is the game's
        for (const b of buttons) b.el.hidden = !play;
        layout();
    }

    // --- fingers ---------------------------------------------------------------

    function nearest(x, y, reach) {
        let best = null, room = reach * unit;
        for (const b of buttons) {
            if (!PLACES[b.id]) continue;
            const beside = Math.hypot(x - b.x, y - b.y) - b.r;
            if (beside < room) {
                room = beside;
                best = b;
            }
        }
        return best;
    }

    function moveStick(finger, x, y) {
        const travel = STICK.travel * unit;
        let dx = x - finger.stick.x, dy = y - finger.stick.y;
        const far = Math.hypot(dx, dy);
        if (far > travel) { // the stick comes along, so turning back is always a short way
            finger.stick.x += dx * (1 - travel / far);
            finger.stick.y += dy * (1 - travel / far);
            dx *= travel / far;
            dy *= travel / far;
        }
        axes = [dx / travel, dy / travel];
        placeRing(finger.stick.x, finger.stick.y);
    }

    function press(finger, button) {
        if (finger.button === button) return;
        finger.button = button;
        if (button) {
            finger.loose = false;
            pressed.add(button.index);
        }
    }

    function onTouch(ev) {
        ev.preventDefault(); // no zoom, no scrolling and no mouse events
        for (const t of ev.changedTouches) {
            let finger = ev.type === "touchstart" ? null : fingers.get(t.identifier);
            if (ev.type === "touchend" || ev.type === "touchcancel") {
                fingers.delete(t.identifier);
                if (finger && finger.stick) {
                    axes = [0, 0];
                    restRing();
                }
            } else {
                if (!finger) { // also one that was down before the controls came
                    finger = ev.currentTarget === stickZone ? { stick: { x: t.clientX, y: t.clientY } } : {};
                    fingers.set(t.identifier, finger);
                }
                if (finger.stick) moveStick(finger, t.clientX, t.clientY);
                else press(finger, nearest(t.clientX, t.clientY, finger.loose ? 0 : REACH)); // sliding from jump to dash works, too
            }
        }
        paint();
    }

    function held() {
        const down = new Set();
        for (const f of fingers.values()) if (f.button) down.add(f.button.index);
        return down;
    }

    function paint() {
        const down = held();
        for (const b of buttons) b.el.classList.toggle("down", down.has(b.index));
        ring.classList.toggle("down", [...fingers.values()].some((f) => f.stick));
    }

    function letGo() {
        fingers.clear();
        pressed.clear();
        axes = [0, 0];
        if (layer) paint();
    }

    function setActive(on) {
        if (active === on) return;
        active = on;
        letGo();
        refresh();
    }

    window.__ninjaTouch = {
        // {stick: bool, buttons: [{id, button (its number on a gamepad), icon}]}
        show(json) {
            shown = JSON.parse(json);
            pressed.clear();
            for (const b of buttons) b.el.remove();
            buttons = shown.buttons.map((b) => {
                const el = make("div", PLACES[b.id] ? "round" : "round corner", layer);
                drawIcon(el, b.icon);
                const button = { id: b.id, index: b.button, el };
                if (!PLACES[b.id]) {
                    el.addEventListener("touchstart", (ev) => { ev.preventDefault(); pressed.add(b.button); }, { passive: false });
                }
                return button;
            });
            for (const [id, finger] of fingers) { // the thumbs lie where they were: that is no new press
                if (finger.stick) {
                    if (shown.stick) continue;
                    fingers.delete(id);
                    axes = [0, 0];
                } else {
                    finger.button = buttons.find((b) => finger.button && b.id === finger.button.id) || null;
                    finger.loose = !finger.button; // must slide onto a button, not just near one
                }
            }
            refresh();
            paint();
        },
        // The fingers as a gamepad's state (as __ninjaPollGamepads reports one), or null
        pad() {
            if (!active) return null;
            let mask = 0;
            for (const index of held()) mask |= 1 << index;
            for (const index of pressed) mask |= 1 << index;
            pressed.clear();
            return { ...PAD, p: mask, v: [], a: axes };
        },
        otherInput() { setActive(false); },
        // For the options (web_runtime.page_fullscreen)
        fullscreen() {
            if (installed || document.fullscreenElement) return "on";
            return viaHomeScreen ? "how" : document.fullscreenEnabled ? "off" : "";
        },
        toggleFullscreen: goFullscreen,
    };

    // A swipe from the edge of the screen starts on the page, then the system takes it to
    // leave the game. SDL makes a tap of that, so slide the finger off the picture first.
    window.addEventListener("touchcancel", (ev) => {
        const target = document.getElementById("canvas");
        if (ev.target !== target) return;
        const touches = [...ev.changedTouches].map(({ identifier, clientY }) => ({ identifier, target, clientX: -1, clientY }));
        // (a plain event with the fields SDL reads: not every Safari can construct a TouchEvent)
        target.dispatchEvent(Object.assign(new Event("touchmove"), { touches, changedTouches: touches, targetTouches: touches }));
    }, { capture: true, passive: true });
    window.addEventListener("touchstart", () => setActive(true), { capture: true, passive: true });
    window.addEventListener("keydown", (ev) => { if (ev.isTrusted) setActive(false); }, { capture: true, passive: true });
    const relayout = () => { layout(); setTimeout(layout, 300); };
    window.addEventListener("resize", relayout, { passive: true });
    window.addEventListener("orientationchange", relayout, { passive: true });
    window.addEventListener("pageshow", relayout, { passive: true });
    if (window.visualViewport && typeof window.visualViewport.addEventListener === "function") {
        window.visualViewport.addEventListener("resize", layout, { passive: true });
    }
    window.addEventListener("blur", letGo);
    document.addEventListener("visibilitychange", letGo);
    document.addEventListener("DOMContentLoaded", () => {
        build();
        refresh();
        if (viaHomeScreen && window.top === window) showHomeScreen();
    });
})();
