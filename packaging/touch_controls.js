// On-screen controls for phones and tablets: a stick under the left thumb and
// buttons under the right one, drawn over the page, so they stand in the bars
// beside the picture where there are any and cost the game no frame time.
//
// The game says what it needs, __ninjaTouch.show(json), and reads the fingers as
// one more gamepad, __ninjaTouch.pad() (scripts/touch_controls.py, web.tmpl).
// They come with the first touch and go when a key or a real gamepad is used.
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

    const only = window.matchMedia && matchMedia("(hover: none) and (pointer: coarse)").matches;
    let active = only;
    let shown = { stick: false, buttons: [] };
    let unit = 1;
    let layer, stickZone, buttonZone, ring, knob, turn, full;
    let buttons = []; // {id, index, el, x, y, r}
    const fingers = new Map(); // touch id -> {stick: {x, y}} or {button}
    const pressed = new Set(); // since the game last looked: a tap shorter than a frame counts
    let axes = [0, 0];

    const css = `
        #touch, #touch * { touch-action: none; user-select: none; -webkit-user-select: none;
            -webkit-touch-callout: none; -webkit-tap-highlight-color: transparent; }
        #touch { position: fixed; inset: 0; z-index: 1000; pointer-events: none; }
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
        #touch .turn { position: absolute; top: 24px; left: 0; right: 0; text-align: center;
            color: #96afc8; font: 10px/2 "Press Start 2P", monospace; }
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
        turn = make("div", "turn", layer);
        turn.textContent = "Turn the screen for a bigger picture";
        full = make("div", "round corner", layer);
        drawIcon(full, FULLSCREEN);
        full.addEventListener("click", goFullscreen);
        for (const name of ["touchstart", "touchmove", "touchend", "touchcancel"]) {
            for (const zone of [stickZone, buttonZone]) zone.addEventListener(name, onTouch, { passive: false });
        }
    }

    function goFullscreen() {
        if (document.fullscreenElement) {
            document.exitFullscreen();
            return;
        }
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

    function restRing() {
        const size = STICK.size * unit;
        placeRing(STICK.left * unit + size / 2, window.innerHeight - STICK.bottom * unit - size / 2);
    }

    function layout() {
        if (!layer) return;
        const w = window.innerWidth, h = window.innerHeight;
        unit = Math.max(0.8, Math.min(1.3, Math.min(w, h) / 360));
        const box = document.getElementById("canvas").getBoundingClientRect();
        const bar = Math.max(0, w - box.right); // beside the picture
        const above = Math.max(0, box.top);
        const corner = CORNER * unit;
        const room = corner + 12;
        for (const b of buttons) {
            const place = PLACES[b.id];
            const size = place ? place.size * unit : corner;
            b.r = size / 2;
            if (place) {
                b.x = w - place.right * unit - b.r;
                b.y = h - place.bottom * unit - b.r;
            } else { // top right: in the bar, else under the clock
                b.x = w - 6 - b.r;
                b.y = b.r + 6 + (bar >= room || above >= room ? 0 : box.top + box.height * 0.11);
            }
            put(b.el, b.x, b.y, size);
        }
        if (![...fingers.values()].some((f) => f.stick)) restRing();
        const portrait = h > w;
        turn.hidden = !portrait;
        turn.style.top = `${Math.max(8, box.top - 40)}px`;
        full.hidden = !document.fullscreenEnabled || !(bar >= room || above >= room);
        put(full, 6 + corner / 2, 6 + corner / 2, corner);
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

    function nearest(x, y) {
        let best = null, room = REACH * unit;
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
        if (button) pressed.add(button.index);
    }

    function onTouch(ev) {
        ev.preventDefault(); // no zoom, no scrolling and no mouse events
        for (const t of ev.changedTouches) {
            let finger = fingers.get(t.identifier);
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
                else press(finger, nearest(t.clientX, t.clientY)); // sliding from jump to dash works, too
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
            const stick = shown.stick && [...fingers].find(([, f]) => f.stick);
            const pushed = axes;
            letGo();
            if (stick) { // it stays under the thumb
                fingers.set(...stick);
                axes = pushed;
            }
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
    };

    window.addEventListener("touchstart", () => setActive(true), { capture: true, passive: true });
    window.addEventListener("keydown", (ev) => { if (ev.isTrusted) setActive(false); }, { capture: true, passive: true });
    window.addEventListener("resize", () => { layout(); setTimeout(layout, 300); }, { passive: true });
    window.addEventListener("blur", letGo);
    document.addEventListener("visibilitychange", letGo);
    document.addEventListener("DOMContentLoaded", () => {
        build();
        refresh();
    });
})();
