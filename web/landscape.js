// The game is in landscape only, as other phone games are: on a phone held upright the
// page lies on its side, so the player turns the phone and never sees a small picture.
//
// Android turns the screen itself, for an app on the Home Screen (manifest.json) and in
// full screen (touch_controls.js). An iPhone lets no page do that
// (https://caniuse.com/mdn-manifests_webapp_orientation,
// https://caniuse.com/mdn-api_screenorientation_lock), so here CSS turns the body.
// Once the phone turns the page, because its rotation is not locked, it lies right as it is.
//
// Whatever measures the page gets the numbers of the turned one: the size of the window,
// the place of an element, where a finger is. So pygbag, SDL and touch_controls.js need
// not know. Load this first: the others must hear of a "resize" after it.
(function initLandscape() {
    const phone = matchMedia("(pointer: coarse)");
    const getter = (owner, name) => Object.getOwnPropertyDescriptor(owner, name).get;
    const redefine = (owner, name, get) => Object.defineProperty(owner, name, { configurable: true, enumerable: true, get });
    const innerWidth = getter(window, "innerWidth"), innerHeight = getter(window, "innerHeight");
    const style = document.head.appendChild(document.createElement("style"));

    let turn = 0; // degrees clockwise: 0, 90 or -90
    let w = 0, h = 0; // the window as it is
    // Which way: 90 for the upper end of the phone on the left, -90 on the right. As the player
    // held it last, so the picture stays where it is when the phone takes itself for upright.
    let side = 90;
    window.__ninjaTurned = () => turn !== 0;

    for (const { prototype } of [window.MouseEvent, window.Touch].filter(Boolean)) {
        const x = getter(prototype, "clientX"), y = getter(prototype, "clientY");
        redefine(prototype, "clientX", function () {
            return !turn ? x.call(this) : turn > 0 ? y.call(this) : h - y.call(this);
        });
        redefine(prototype, "clientY", function () {
            return !turn ? y.call(this) : turn > 0 ? w - x.call(this) : x.call(this);
        });
    }
    const rectOf = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function getBoundingClientRect() {
        const r = rectOf.call(this);
        if (!turn) return r;
        return turn > 0 ? new DOMRect(r.top, w - r.right, r.height, r.width) : new DOMRect(h - r.bottom, r.left, r.height, r.width);
    };
    redefine(window, "innerWidth", () => {
        fit();
        return turn ? h : w;
    });
    redefine(window, "innerHeight", () => {
        fit();
        return turn ? w : h;
    });

    // Look at the window anew; whether anything changed
    function fit() {
        const before = `${turn} ${w} ${h}`;
        const nw = Math.round(innerWidth.call(window));
        const nh = Math.round(innerHeight.call(window));
        if (nw <= 0 || nh <= 0) return false;
        w = nw;
        h = nh;
        if (w > h && window.orientation) side = window.orientation;
        turn = phone.matches && h > w ? side : 0;
        if (`${turn} ${w} ${h}` === before) return false;
        const edges = turn > 0 ? ["right", "bottom", "left", "top"] : ["left", "top", "right", "bottom"];
        style.textContent = !turn ? "" : `
            html body { position: fixed; top: 0; left: 0; right: auto; bottom: auto; width: ${h}px; height: ${w}px; transform-origin: 0 0;
                transform: ${turn > 0 ? `translate(${w}px, 0px)` : `translate(0px, ${h}px)`} rotate(${turn}deg); }
            body #touch { padding: ${edges.map((edge) => `env(safe-area-inset-${edge})`).join(" ")}; }
        `;
        if (typeof window.scrollTo === "function") window.scrollTo(0, 0);
        return true;
    }

    function notify() {
        if (fit() && typeof window.dispatchEvent === "function") {
            window.dispatchEvent(new Event("resize"));
        }
    }

    function settle() {
        fit();
        // (an iPhone can still tell the old size right after it was turned or launched)
        setTimeout(notify, 100);
        setTimeout(notify, 350);
    }

    fit();
    window.addEventListener("orientationchange", () => {
        notify();
        setTimeout(notify, 100);
        setTimeout(notify, 350);
    });
    window.addEventListener("resize", settle);
    window.addEventListener("pageshow", notify);
    window.addEventListener("load", notify);
    if (typeof document.addEventListener === "function") {
        document.addEventListener("DOMContentLoaded", notify);
    }
    if (window.visualViewport && typeof window.visualViewport.addEventListener === "function") {
        window.visualViewport.addEventListener("resize", notify);
    }
})();
