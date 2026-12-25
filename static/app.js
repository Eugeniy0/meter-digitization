"use strict";

document.addEventListener("DOMContentLoaded", () => {
  // --- Small form helpers (kept out of inline handlers for CSP) ---
  document.querySelectorAll("select.auto-submit").forEach(select => {
    select.addEventListener("change", () => select.form.submit());
  });
  document.querySelectorAll("form.confirm-form").forEach(form => {
    form.addEventListener("submit", event => {
      if (!confirm(form.dataset.confirm || "Продолжить?")) event.preventDefault();
    });
  });

  // --- Consumption chart (history page) ---
  const chart = document.getElementById("chart");
  if (chart) {
    let data;
    try { data = JSON.parse(chart.dataset.values || "[]"); } catch (_) { data = []; }
    const deltaOf = d => (d.consumption !== undefined ? d.consumption : d.delta);
    const max = Math.max(1, ...data.map(d => Math.abs(deltaOf(d))));
    const width = chart.clientWidth || 600;
    const barWidth = Math.max(12, Math.min(60, width / (data.length + 1) - 10));
    data.forEach((d, i) => {
      const delta = deltaOf(d);
      const bar = document.createElement("div");
      bar.className = "bar" + (delta < 0 ? " negative" : "");
      bar.style.left = `${i * (barWidth + 10) + 10}px`;
      bar.style.width = `${barWidth}px`;
      bar.style.height = `${Math.max(2, Math.abs(delta) / max * 200)}px`;
      const label = document.createElement("span");
      label.textContent = delta;
      bar.appendChild(label);
      chart.appendChild(bar);
    });
  }

  // --- Reading form: camera capture + automatic recognition ---
  const form = document.getElementById("reading-form");
  if (!form) return;

  const openBtn = document.getElementById("open-camera");
  const video = document.getElementById("camera-preview");
  const canvas = document.getElementById("camera-canvas");
  const cameraStatus = document.getElementById("camera-status");
  const photoInput = document.getElementById("photo");
  const preview = document.getElementById("photo-preview");
  const valueInput = document.getElementById("value");
  const originalInput = document.getElementById("original-value");
  const imageInput = document.getElementById("image-path");
  const recognizeStatus = document.getElementById("recognize-status");
  const recognizeUrl = form.dataset.recognizeUrl;

  // Browsers only allow getUserMedia in a secure context (HTTPS or localhost).
  const cameraBlocked = !window.isSecureContext
    && !["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
  if (cameraBlocked && openBtn) {
    openBtn.disabled = true;
    if (cameraStatus) {
      cameraStatus.textContent =
        "Камера недоступна по HTTP с другого адреса. Откройте сайт по HTTPS (порт 8443) или на localhost.";
    }
  }

  const setRecognizeStatus = (message, kind) => {
    if (!recognizeStatus) return;
    recognizeStatus.textContent = message;
    recognizeStatus.className = kind === "success" ? "flash success"
      : kind === "error" ? "flash warning" : "hint";
  };

  // Ask the server to read the dial value from the selected photo and
  // prefill the field: the neural step does the reading, the human confirms.
  const recognizePhoto = async () => {
    const file = photoInput && photoInput.files[0];
    if (!file || !recognizeUrl) return;
    setRecognizeStatus("Идёт распознавание показания…", "hint");
    const body = new FormData();
    body.append("photo", file);
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const headers = csrfMeta ? { "X-CSRF-Token": csrfMeta.content } : {};
    try {
      const response = await fetch(recognizeUrl, { method: "POST", body, headers });
      const data = await response.json();
      if (data.image_path && imageInput) imageInput.value = data.image_path;
      if (data.value !== null && data.value !== undefined) {
        // Keep the value exactly as recognized: no rounding of 492.80 to 493.
        if (valueInput) valueInput.value = data.value;
        if (originalInput) originalInput.value = data.value;
        const confidence = Math.round((data.confidence || 0) * 100);
        const shown = data.pattern || data.text;
        const partial = data.pattern && data.pattern.includes("X");
        setRecognizeStatus(
          partial
            ? `Распознано частично: ${shown} (уверенность ${confidence}%). Цифры вместо X введите вручную.`
            : `Распознано: ${shown} (уверенность ${confidence}%). Проверьте значение и подтвердите сохранение.`,
          partial ? "error" : "success"
        );
      } else {
        setRecognizeStatus(
          (data.error || "Не удалось распознать показание") + ". Введите значение вручную.",
          "error"
        );
      }
    } catch (err) {
      setRecognizeStatus("Ошибка распознавания: " + err.message, "error");
    }
  };

  // Shrink very large phone photos before upload, when the browser allows it.
  const shrinkPhoto = async () => {
    const file = photoInput.files[0];
    if (!file || file.size <= 8 * 1024 * 1024) return;
    try {
      const bitmap = await createImageBitmap(file);
      const scale = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height));
      const shot = document.createElement("canvas");
      shot.width = Math.round(bitmap.width * scale);
      shot.height = Math.round(bitmap.height * scale);
      shot.getContext("2d").drawImage(bitmap, 0, 0, shot.width, shot.height);
      const blob = await new Promise(resolve => shot.toBlob(resolve, "image/jpeg", 0.88));
      if (!blob) return;
      const dt = new DataTransfer();
      dt.items.add(new File([blob], "photo.jpg", { type: "image/jpeg" }));
      photoInput.files = dt.files;
      preview.src = URL.createObjectURL(blob);
    } catch (_) {
      // Browser cannot replace the file: the original will be sent.
    }
  };

  if (photoInput) {
    photoInput.addEventListener("change", async () => {
      const file = photoInput.files[0];
      if (!file) return;
      preview.src = URL.createObjectURL(file);
      preview.hidden = false;
      await shrinkPhoto();
      await recognizePhoto();
    });
  }

  let stream = null;
  let cameraMode = false;
  const stopCamera = () => {
    if (stream) stream.getTracks().forEach(track => track.stop());
    stream = null;
    video.hidden = true;
    if (openBtn) openBtn.textContent = "Съёмка с камеры";
    cameraMode = false;
  };

  if (openBtn) {
    openBtn.addEventListener("click", async () => {
      if (cameraBlocked) return;
      if (cameraMode) {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext("2d").drawImage(video, 0, 0);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", 0.9));
        stopCamera();
        if (!blob) return;
        const file = new File([blob], "camera.jpg", { type: "image/jpeg" });
        try {
          const dt = new DataTransfer();
          dt.items.add(file);
          photoInput.files = dt.files;
        } catch (_) {
          if (cameraStatus) cameraStatus.textContent = "Браузер не позволяет подставить снимок в форму.";
          return;
        }
        preview.src = URL.createObjectURL(file);
        preview.hidden = false;
        if (cameraStatus) cameraStatus.textContent = "Кадр взят.";
        await recognizePhoto();
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        if (cameraStatus) cameraStatus.textContent = "Камера недоступна в этом браузере";
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } }, audio: false
        });
        video.srcObject = stream;
        video.hidden = false;
        cameraMode = true;
        openBtn.textContent = "Снять кадр";
        if (cameraStatus) cameraStatus.textContent = "Наведите камеру на циферблат и нажмите «Снять кадр».";
      } catch (err) {
        if (cameraStatus) cameraStatus.textContent = "Ошибка доступа к камере: " + err.message;
      }
    });
  }
});
