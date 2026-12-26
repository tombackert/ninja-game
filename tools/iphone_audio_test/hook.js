// Reports everything about sound that a page does to the server (server.py).
(() => {
    const t0 = Date.now();
    const where = location.pathname + location.search;
    window.report = (...what) => {
        const line = [where, ((Date.now() - t0) / 1000).toFixed(1) + "s", ...what].join(" ");
        navigator.sendBeacon("/log", line);
    };
    const session = () => (navigator.audioSession ? navigator.audioSession.type + "/" + navigator.audioSession.state : "none");
    report("LOAD standalone", navigator.standalone, "session", session(), "ua", navigator.userAgent);

    const media = HTMLMediaElement.prototype;
    const ids = new Map();
    const id = (el) => {
        if (!ids.has(el)) {
            ids.set(el, ids.size + 1);
            for (const ev of ["loadedmetadata", "playing", "pause", "ended", "error"]) {
                el.addEventListener(ev, () => report("element", id(el), ev, "duration", el.duration, "src", el.src.slice(0, 40)));
            }
        }
        return ids.get(el);
    };
    const play = media.play;
    media.play = function () {
        report("element", id(this), "PLAY()", "duration", this.duration, new Error().stack.split("\n").slice(1, 4).join(" < ").slice(0, 300));
        return play.apply(this, arguments);
    };
    const src = Object.getOwnPropertyDescriptor(media, "src");
    Object.defineProperty(media, "src", { ...src, set(v) { report("element", id(this), "src =", String(v).slice(0, 60)); src.set.call(this, v); } });
    const NativeAudio = window.Audio;
    window.Audio = new Proxy(NativeAudio, { construct(target, args) { const el = new target(...args); report("element", id(el), "new Audio", args.map(String).join().slice(0, 60)); return el; } });

    const contexts = [];
    for (const name of ["AudioContext", "webkitAudioContext"]) {
        const Native = window[name];
        if (typeof Native !== "function") continue;
        window[name] = new Proxy(Native, {
            construct(target, args) {
                const ctx = new target(...args);
                contexts.push(ctx);
                const n = contexts.length;
                report("context", n, "new", name, ctx.state, ctx.sampleRate);
                ctx.addEventListener("statechange", () => report("context", n, ctx.state));
                return ctx;
            },
        });
    }
    const state = (why) => report(why, "session", session(), "contexts", contexts.map((c) => c.state).join() || "-", "elements",
        [...ids.keys()].map((e) => (e.paused ? "paused" : "PLAYING") + ":" + e.duration).join() || "-", "music", typeof window.__ninjaMusic, "page", window.__ninjaVersion,
        "metadata", String(navigator.mediaSession && navigator.mediaSession.metadata), navigator.mediaSession && navigator.mediaSession.playbackState);
    window.reportState = state;
    for (const ev of ["visibilitychange", "pagehide", "pageshow", "freeze", "blur", "focus"]) {
        (ev === "visibilitychange" ? document : window).addEventListener(ev, () => state(ev + " " + document.visibilityState));
    }
    window.addEventListener("touchend", () => setTimeout(state, 1000, "after touch"), { passive: true });
    window.addEventListener("touchcancel", () => state("touchcancel"), { passive: true });
    window.addEventListener("error", (e) => report("ERROR", e.message));
    window.addEventListener("unhandledrejection", (e) => report("REJECTED", String(e.reason)));
    setInterval(state, 15000, "still");
})();
