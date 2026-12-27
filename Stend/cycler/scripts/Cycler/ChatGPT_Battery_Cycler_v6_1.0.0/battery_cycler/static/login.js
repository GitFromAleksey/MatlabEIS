"use strict";
document.querySelector("#login-form").addEventListener("submit", async e => {
  e.preventDefault();
  const form = e.currentTarget, button = form.querySelector("button"), error = document.querySelector("#login-error");
  error.textContent = ""; button.disabled = true;
  try {
    const res = await fetch("/api/login", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({username: form.username.value, password: form.password.value})});
    if (!res.ok) { const obj = await res.json(); throw new Error(obj.detail || "Sign in failed"); }
    location.replace("/");
  } catch (err) { error.textContent = err.message; }
  finally { button.disabled = false; }
});
