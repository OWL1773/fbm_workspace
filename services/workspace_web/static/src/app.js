document.addEventListener("htmx:responseError", () => {
  const region = document.querySelector("[data-error-region]");
  if (region) region.textContent = "Не удалось выполнить действие. Обновите страницу и повторите.";
});
