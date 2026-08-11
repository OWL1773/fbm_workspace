"use strict";
document.addEventListener("htmx:responseError",()=>{const e=document.querySelector("[data-error-region]");e&&(e.textContent="Не удалось выполнить действие. Обновите страницу и повторите.")});
