// Tells the user when a command could not be sent.
(function () {
  function setNoticeHidden(isHidden) {
    const notice = document.getElementById("command-failed-notice");
    if (notice !== null) {
      notice.hidden = isHidden;
    }
  }

  document.addEventListener("htmx:afterRequest", (event) => {
    if (!event.detail.pathInfo.requestPath.includes("/actions/")) {
      return;
    }
    if (event.detail.successful) {
      setNoticeHidden(true);
      return;
    }
    // A switch flips before its command is sent.
    if (event.detail.elt.type === "checkbox") {
      event.detail.elt.checked = !event.detail.elt.checked;
    }
    setNoticeHidden(false);
  });

  document.addEventListener("click", (event) => {
    if (event.target.closest(".command-failed-close") !== null) {
      setNoticeHidden(true);
    }
  });
})();
