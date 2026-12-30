(() => {
  const http = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const response = await http(...args);
    if (response.status === 401) location.replace("/login");
    return response;
  };
  const verify = async () => {
    try {
      const response = await http("/api/session");
      if (!response.ok || (await response.json()).name !== document.body.dataset.account)
        location.replace("/login");
    } catch {
      /* Keep the offline warning visible until the service responds. */
    }
  };
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) verify();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) verify();
  });
  setInterval(verify, 60000);
})();
