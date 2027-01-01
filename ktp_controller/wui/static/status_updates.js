(function () {
  const prefix = document.documentElement.dataset.prefix || "";
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const wsUrl = `${scheme}://${location.host}${prefix}/ws`;
  let reconnectDelay = 1000;
  const maxReconnectDelay = 8000;
  // The server is unreachable when the socket to WUI is down, and when
  // WUI tells that it cannot reach the API or that the API cannot reach
  // Agent. Once it has been, the page is reloaded when WUI tells that
  // the server is reachable again: what the page shows is outdated, and
  // there may be new code available. A mere reconnection is not enough,
  // as a restarted WUI might not have reached the API yet, and the page
  // could not be loaded.
  let hasDisconnected = false;
  let isOverlayShown = false;
  // Showing the overlay is delayed and cancellable: a normal page
  // navigation (e.g. the locale switcher's form submit) also closes
  // the socket as the page unloads, which would otherwise flash the
  // overlay for one frame right before the new page loads. Delaying
  // it lets that kind of momentary close resolve (page gone, or
  // socket back open) before the overlay ever gets a chance to paint.
  const overlayShowDelayMs = 500;
  let overlayShowTimer = null;
  let lostAt = null;
  // Set once the page starts navigating away (logout, locale switch,
  // or this script's own login-redirect/reload below), so a retry
  // that was already scheduled doesn't try to open a new socket or
  // fetch in a document that's being torn down.
  let isUnloading = false;
  window.addEventListener("pagehide", () => {
    isUnloading = true;
  });

  function showOverlay() {
    const overlay = document.getElementById("connection-lost-overlay");
    if (overlay === null) {
      return;
    }
    const timestamp = document.getElementById("connection-lost-timestamp");
    if (timestamp !== null) {
      timestamp.textContent = lostAt.toLocaleString(document.documentElement.lang, {
        dateStyle: "short",
        timeStyle: "medium",
      });
    }
    overlay.classList.add("is-visible");
    isOverlayShown = true;
    // The overlay only stops the pointer, this stops also the keyboard
    // from reaching the controls behind it.
    for (const element of document.body.children) {
      if (element !== overlay) {
        element.inert = true;
      }
    }
  }

  function handleUnreachable() {
    if (isOverlayShown || overlayShowTimer !== null) {
      return;
    }
    lostAt = new Date();
    overlayShowTimer = setTimeout(() => {
      overlayShowTimer = null;
      showOverlay();
    }, overlayShowDelayMs);
  }

  function handleReachable() {
    if (hasDisconnected || isOverlayShown) {
      location.reload();
      return;
    }
    clearTimeout(overlayShowTimer);
    overlayShowTimer = null;
  }

  function connect() {
    if (isUnloading) {
      return;
    }
    const sock = new WebSocket(wsUrl);
    sock.addEventListener("open", () => {
      reconnectDelay = 1000;
    });
    sock.addEventListener("message", (event) => {
      if (event.data === "server_unreachable") {
        handleUnreachable();
      } else if (event.data === "server_reachable") {
        handleReachable();
      } else {
        document.body.dispatchEvent(new Event("live-update"));
      }
    });
    sock.addEventListener("close", () => {
      hasDisconnected = true;
      handleUnreachable();
      setTimeout(reconnect, reconnectDelay);
      reconnectDelay = Math.min(reconnectDelay * 2, maxReconnectDelay);
    });
    sock.addEventListener("error", () => sock.close());
  }

  // A closed websocket carries no reliable reason: a real network outage
  // and a rejected handshake (e.g. the session expired while disconnected)
  // both surface identically as a generic abnormal closure. Plain HTTP
  // doesn't have that limitation, so before retrying the socket, probe
  // the page itself and let the server's existing auth handling (login
  // redirect / 403) answer the question directly.
  async function reconnect() {
    if (isUnloading) {
      return;
    }
    try {
      const res = await fetch(location.pathname);
      if (res.redirected && new URL(res.url).pathname === `${prefix}/login`) {
        location.href = res.url;
        return;
      }
      if (res.status === 403) {
        location.reload();
        return;
      }
    } catch {
      // Real network/server outage: fall through and keep retrying the
      // websocket as before.
    }
    connect();
  }

  connect();
})();
