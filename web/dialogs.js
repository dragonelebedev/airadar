/* AI RADAR Latvija — dialogi uz natīvā <dialog> (aizstāj prompt/confirm/alert).
   window.Dialogs = { confirmDialog(opts) -> Promise<boolean>, formDialog(opts) -> Promise<object|null> } */
(function () {
  "use strict";
  const R = () => window.RADAR || {};
  const tr = (k, fb) => { const f = R().t; const v = f ? f(k) : k; return v === k && fb ? fb : v; };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let seq = 0;

  function plateS(p) {
    if (!p) return "";
    return `<span class="plate"><span class="plate__eu">LV</span><span class="plate__text">${esc(p)}</span></span>`;
  }

  function openDialog(dlg, initialFocus) {
    const prev = document.activeElement;
    document.body.appendChild(dlg);
    dlg.showModal();
    (initialFocus || dlg.querySelector("[autofocus]") || dlg.querySelector("button"))?.focus();
    dlg.addEventListener("close", () => {
      dlg.remove();
      if (prev && prev.isConnected && typeof prev.focus === "function") prev.focus();
    }, { once: true });
  }

  function head(o, id) {
    const meta = o.caseUid || o.plate
      ? `<div class="dlg__meta">${o.caseUid ? `<span>${esc(tr("case_word", "Lieta"))} <b class="num">${esc(o.caseUid)}</b></span>` : ""}${plateS(o.plate)}</div>` : "";
    return `<div class="dlg__head"><h2 id="${id}">${esc(o.title || "")}</h2>${meta}</div>`;
  }

  /* confirmDialog({title, body, bodyHTML, caseUid, plate, confirmLabel, cancelLabel, danger, requireText, requireLabel}) */
  function confirmDialog(o = {}) {
    return new Promise((resolve) => {
      const id = `dlg${++seq}`;
      const dlg = document.createElement("dialog");
      dlg.className = "dlg";
      dlg.setAttribute("aria-labelledby", id);
      const req = o.requireText
        ? `<div class="field"><label for="${id}r">${esc(o.requireLabel || "")}</label><input id="${id}r" autocomplete="off" spellcheck="false"></div>` : "";
      dlg.innerHTML = `<form method="dialog">${head(o, id)}
        <div class="dlg__body">${o.bodyHTML || (o.body ? `<p>${esc(o.body)}</p>` : "")}${req}</div>
        <div class="dlg__foot">
          <button type="button" class="btn" data-x="cancel">${esc(o.cancelLabel || tr("cancel", "Atcelt"))}</button>
          <button type="submit" class="btn ${o.danger ? "btn--danger" : "btn--primary"}" data-x="ok">${esc(o.confirmLabel || tr("confirm", "Apstiprināt"))}</button>
        </div></form>`;
      let result = false;
      const ok = dlg.querySelector('[data-x="ok"]');
      const reqIn = dlg.querySelector(`#${id}r`);
      const sync = () => {
        if (!reqIn) return;
        const good = reqIn.value.trim() === String(o.requireText);
        ok.disabled = !good;
        ok.setAttribute("aria-disabled", String(!good));
      };
      if (reqIn) { reqIn.addEventListener("input", sync); sync(); }
      dlg.querySelector('[data-x="cancel"]').onclick = () => dlg.close();
      dlg.querySelector("form").addEventListener("submit", (e) => {
        if (reqIn && reqIn.value.trim() !== String(o.requireText)) { e.preventDefault(); return; }
        result = true;
      });
      dlg.addEventListener("close", () => resolve(result), { once: true });
      // fokuss: pirmais lauks vai drošā poga (ne bīstamā)
      openDialog(dlg, reqIn || (o.danger ? dlg.querySelector('[data-x="cancel"]') : ok));
    });
  }

  /* formDialog({title, intro, caseUid, plate, fields:[{name,label,type,options,required,value,hint,placeholder,autocomplete,inputmode}], submitLabel, danger, validate(values)->{name:msg}}) */
  function formDialog(o = {}) {
    return new Promise((resolve) => {
      const id = `dlg${++seq}`;
      const dlg = document.createElement("dialog");
      dlg.className = `dlg${o.large ? " dlg--lg" : ""}`;
      dlg.setAttribute("aria-labelledby", id);
      const fields = (o.fields || []).map((f, i) => {
        const fid = `${id}f${i}`;
        const common = `id="${fid}" name="${esc(f.name)}"${f.required ? " required aria-required=\"true\"" : ""}${f.autocomplete ? ` autocomplete="${esc(f.autocomplete)}"` : ""}${f.inputmode ? ` inputmode="${esc(f.inputmode)}"` : ""}${f.placeholder ? ` placeholder="${esc(f.placeholder)}"` : ""} aria-describedby="${fid}e${f.hint ? ` ${fid}h` : ""}"`;
        let ctl;
        if (f.type === "textarea") ctl = `<textarea ${common}>${esc(f.value || "")}</textarea>`;
        else if (f.type === "select") ctl = `<select ${common}>${(f.options || []).map((op) => `<option value="${esc(op.value)}"${op.value === f.value ? " selected" : ""}>${esc(op.label)}</option>`).join("")}</select>`;
        else ctl = `<input ${common} type="${esc(f.type || "text")}" value="${esc(f.value || "")}">`;
        return `<div class="field" data-f="${esc(f.name)}"><label for="${fid}">${esc(f.label)}</label>
          ${f.hint ? `<span class="field__hint" id="${fid}h">${esc(f.hint)}</span>` : ""}
          <span class="field__error" id="${fid}e" hidden></span>${ctl}</div>`;
      }).join("");
      dlg.innerHTML = `<form novalidate>${head(o, id)}
        <div class="dlg__body"><div class="error-summary" tabindex="-1" role="alert" hidden><h2>${esc(tr("err_summary", "Jānovērš kļūdas"))}</h2><ul></ul></div>
          ${o.intro ? `<p class="muted">${esc(o.intro)}</p>` : ""}${o.introHTML || ""}${fields}</div>
        <div class="dlg__foot">
          <button type="button" class="btn" data-x="cancel">${esc(o.cancelLabel || tr("cancel", "Atcelt"))}</button>
          <button type="submit" class="btn ${o.danger ? "btn--danger" : "btn--primary"}">${esc(o.submitLabel || tr("save", "Saglabāt"))}</button>
        </div></form>`;
      let result = null;
      const form = dlg.querySelector("form");
      const sum = dlg.querySelector(".error-summary");
      dlg.querySelector('[data-x="cancel"]').onclick = () => dlg.close();
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const vals = {};
        (o.fields || []).forEach((f) => { vals[f.name] = (form.elements[f.name].value || "").trim(); });
        const errs = {};
        (o.fields || []).forEach((f) => { if (f.required && !vals[f.name]) errs[f.name] = f.requiredMsg || tr("err_required", "Aizpildiet šo lauku"); });
        if (o.validate) Object.assign(errs, o.validate(vals) || {});
        dlg.querySelectorAll(".field").forEach((fd) => {
          const n = fd.dataset.f, msg = errs[n], ctl = form.elements[n], er = fd.querySelector(".field__error");
          if (ctl) ctl.setAttribute("aria-invalid", msg ? "true" : "false");
          if (er) { er.hidden = !msg; er.textContent = msg || ""; }
        });
        const keys = Object.keys(errs).filter((k) => errs[k]);
        if (keys.length) {
          sum.hidden = false;
          sum.querySelector("ul").innerHTML = keys.map((k) => {
            const ctl = form.elements[k];
            return `<li><a href="#${ctl ? ctl.id : ""}" data-go="${esc(k)}">${esc(errs[k])}</a></li>`;
          }).join("");
          sum.querySelectorAll("[data-go]").forEach((a) => a.onclick = (ev) => { ev.preventDefault(); form.elements[a.dataset.go]?.focus(); });
          sum.focus();
          return;
        }
        result = vals;
        dlg.close();
      });
      dlg.addEventListener("close", () => resolve(result), { once: true });
      openDialog(dlg, form.querySelector("input,select,textarea"));
    });
  }

  window.Dialogs = { confirmDialog, formDialog };
})();
