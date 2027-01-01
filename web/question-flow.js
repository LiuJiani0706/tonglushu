// Shared, cancellable question navigation for creation and preferences.
export function mountQuestionFlow(
  dialog,
  { storageKey, labels, validate, prepare, skip },
) {
  const form = dialog.querySelector("form");
  const steps = [...form.querySelectorAll(".question-step")];
  const originalSubmit = form.onsubmit;
  const actions = form.querySelector(".actions");
  const submit = actions.querySelector('[type="submit"]');
  const submitLabel = submit.textContent;
  const error = form.querySelector(".form-error");
  const close = dialog.querySelector(".close");
  const stage = form.querySelector(".question-stage");
  const lifecycle = new AbortController();
  let index = Math.min(
    Math.max(Number(sessionStorage.getItem(storageKey + ":step")) || 0, 0),
    steps.length - 1,
  );
  let moving = false,
    saving = false;
  dialog.classList.add("question-dialog");
  form.noValidate = true;
  actions.querySelector(".cancel").remove();
  const back = document.createElement("button");
  back.type = "button";
  back.className = "question-back text-button";
  back.textContent = "上一步";
  actions.prepend(back);
  const footer = document.createElement("div");
  footer.className = "question-footer";
  actions.before(footer);
  footer.append(error, actions);
  const footnote = document.createElement(skip ? "button" : "p");
  footnote.className = "question-skip";
  footnote.textContent = skip
    ? "先跳过，进入路书"
    : "不用一次想好，返回修改时内容会保留。";
  if (skip) {
    footnote.type = "button";
    footnote.onclick = () => {
      if (!saving && !moving) {
        skip();
        dialog.close();
      }
    };
  }
  footer.append(footnote);
  const progress = form.querySelector(".question-progress");
  function update() {
    steps.forEach((step, n) => {
      step.hidden = n !== index;
    });
    prepare?.(index, form);
    progress.querySelector(".question-count").textContent =
      `第 ${index + 1} 步，共 ${steps.length} 步`;
    progress.querySelector(".question-label").textContent = labels[index];
    progress
      .querySelectorAll(".question-track span")
      .forEach((dot, n) => dot.classList.toggle("filled", n <= index));
    back.hidden = index === 0;
    back.tabIndex = index ? 0 : -1;
    submit.textContent = index === steps.length - 1 ? submitLabel : "继续";
    sessionStorage.setItem(storageKey + ":step", String(index));
  }
  function clearError() {
    error.hidden = true;
    error.textContent = "";
  }
  function issue(n) {
    const custom = validate?.(n, form);
    if (custom) return custom;
    for (const input of steps[n].querySelectorAll("input, select, textarea")) {
      if (input.disabled || input.type === "hidden") continue;
      if (input.required && !input.value.trim())
        return { input, message: "先填一下这一项，再继续吧。" };
      if (!input.checkValidity())
        return { input, message: input.validationMessage };
    }
    return null;
  }
  function showError(problem) {
    error.textContent = problem.message;
    error.hidden = false;
    problem.input?.focus({ preventScroll: true });
  }
  async function move(next) {
    if (moving || saving || next === index || next < 0 || next >= steps.length)
      return;
    moving = true;
    back.disabled = submit.disabled = true;
    clearError();
    const direction = next > index ? 1 : -1;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const old = steps[index];
    const play = async (element, frames, duration) => {
      if (reduced) return;
      const animation = element.animate(frames, {
        duration,
        easing: "cubic-bezier(.22,1,.36,1)",
      });
      lifecycle.signal.addEventListener("abort", () => animation.cancel(), {
        once: true,
      });
      try {
        await animation.finished;
      } catch {
        /* Closing cancels the transition. */
      }
    };
    try {
      await play(
        old,
        [
          { opacity: 1, transform: "translateX(0)" },
          { opacity: 0, transform: `translateX(${-8 * direction}px)` },
        ],
        90,
      );
      if (lifecycle.signal.aborted) return;
      index = next;
      update();
      stage.scrollTop = 0;
      await play(
        steps[index],
        [
          { opacity: 0, transform: `translateX(${8 * direction}px)` },
          { opacity: 1, transform: "translateX(0)" },
        ],
        240,
      );
      if (!lifecycle.signal.aborted)
        steps[index].querySelector("h3").focus({ preventScroll: true });
    } finally {
      moving = false;
      back.disabled = submit.disabled = false;
    }
  }
  back.onclick = () => move(index - 1);
  form.addEventListener(
    "click",
    (e) => {
      const button = e.target.closest("[data-question]");
      if (button) move(Number(button.dataset.question));
    },
    { signal: lifecycle.signal },
  );
  form.addEventListener("input", clearError, { signal: lifecycle.signal });
  form.addEventListener("change", clearError, { signal: lifecycle.signal });
  form.addEventListener(
    "keydown",
    (e) => {
      if (e.key === "Enter" && (e.isComposing || e.keyCode === 229))
        e.preventDefault();
    },
    { signal: lifecycle.signal },
  );
  dialog.addEventListener(
    "cancel",
    (e) => {
      if (saving) e.preventDefault();
    },
    { signal: lifecycle.signal },
  );
  const onClose = () => {
    // Native close events are queued: creation may already have opened preferences.
    if (!dialog.open || dialog.querySelector("form") !== form) {
      lifecycle.abort();
      dialog.removeEventListener("close", onClose);
    }
  };
  dialog.addEventListener("close", onClose);
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (moving || saving) return;
    const problem = issue(index);
    if (problem) return showError(problem);
    if (index < steps.length - 1) return move(index + 1);
    for (let n = 0; n < steps.length; n++) {
      const invalid = issue(n);
      if (invalid) {
        await move(n);
        showError(invalid);
        return;
      }
    }
    clearError();
    saving = true;
    back.disabled = close.disabled = submit.disabled = true;
    if (skip) footnote.disabled = true;
    submit.textContent = submitLabel === "创建路书" ? "正在创建…" : "正在保存…";
    form.setAttribute("aria-busy", "true");
    await originalSubmit({
      preventDefault() {},
      target: form,
      submitter: submit,
    });
    if (!sessionStorage.getItem(storageKey))
      sessionStorage.removeItem(storageKey + ":step");
    saving = false;
    back.disabled = close.disabled = submit.disabled = false;
    if (skip) footnote.disabled = false;
    submit.textContent = submitLabel;
    form.removeAttribute("aria-busy");
  };
  update();
  steps[index].querySelector("h3").focus({ preventScroll: true });
  return { form };
}
