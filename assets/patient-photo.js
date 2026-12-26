(function () {
  "use strict";

  var MAX_DATA_URL_LENGTH = 130000;

  function setStatus(widget, message) {
    var status = widget.querySelector("[data-photo-status]");
    if (status) {
      status.textContent = message;
    }
  }

  function setHidden(element, hidden) {
    if (hidden) {
      element.setAttribute("hidden", "");
    } else {
      element.removeAttribute("hidden");
    }
  }

  function stopTracks(stream) {
    stream.getTracks().forEach(function (track) { track.stop(); });
  }

  function stopStream(widget) {
    widget._request = null;
    if (!widget._photoStream) return;
    stopTracks(widget._photoStream);
    widget._photoStream = null;
    widget.querySelector("[data-photo-video]").srcObject = null;
  }

  function setupWidget(widget) {
    var input = widget.querySelector("[data-photo-input]");
    var video = widget.querySelector("[data-photo-video]");
    var preview = widget.querySelector("[data-photo-preview]");
    var canvas = widget.querySelector("[data-photo-canvas]");
    var placeholder = widget.querySelector(".photo-placeholder");
    var startButton = widget.querySelector("[data-photo-start]");
    var captureButton = widget.querySelector("[data-photo-capture]");
    var retakeButton = widget.querySelector("[data-photo-retake]");

    if (!input || !video || !preview || !canvas || !startButton || !captureButton || !retakeButton) {
      return;
    }

    var section = widget.closest("details");

    function closeCamera() {
      if (!widget._photoStream && !widget._request) return;
      stopStream(widget);
      setHidden(video, true);
      setHidden(preview, !preview.getAttribute("src"));
      if (placeholder) setHidden(placeholder, !!preview.getAttribute("src"));
      startButton.disabled = false;
      captureButton.disabled = true;
      retakeButton.disabled = !input.value;
      setStatus(widget, "Câmera desligada.");
    }

    function unavailable() {
      return document.hidden || (section && !section.open);
    }

    async function openCamera() {
      if (unavailable() || widget._request || widget._photoStream) return;
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setStatus(widget, "Câmera indisponível neste navegador.");
        return;
      }
      var request = {};
      widget._request = request;
      startButton.disabled = true;
      setStatus(widget, "Aguardando autorização da câmera…");
      var stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false, video: { facingMode: "user", width: { ideal: 480 }, height: { ideal: 640 } }
        });
      } catch {
        return cameraFailed(request);
      }
      if (widget._request !== request || unavailable()) return stopTracks(stream);
      widget._request = null;
      widget._photoStream = stream;
      video.srcObject = stream;
      setHidden(video, false);
      setHidden(preview, true);
      if (placeholder) setHidden(placeholder, true);
      captureButton.disabled = false;
      retakeButton.disabled = true;
      setStatus(widget, "Câmera ativa.");
    }

    function cameraFailed(request) {
      if (request !== widget._request) return;
      closeCamera();
      setStatus(widget, "Não foi possível acessar a câmera. Confira a permissão e tente novamente.");
    }

    function closeIfHidden() {
      if (unavailable()) closeCamera();
    }

    startButton.addEventListener("click", openCamera);
    if (section) section.addEventListener("toggle", closeIfHidden);
    document.addEventListener("visibilitychange", closeIfHidden);
    window.addEventListener("pagehide", closeCamera);

    captureButton.addEventListener("click", function () {
      var width = video.videoWidth || 320;
      var height = video.videoHeight || 240;
      var targetWidth = 240;
      var targetHeight = 320;
      var sourceRatio = width / height;
      var targetRatio = targetWidth / targetHeight;
      var sourceWidth = width;
      var sourceHeight = height;
      var sourceX = 0;
      var sourceY = 0;

      if (sourceRatio > targetRatio) {
        sourceWidth = Math.round(height * targetRatio);
        sourceX = Math.round((width - sourceWidth) / 2);
      } else {
        sourceHeight = Math.round(width / targetRatio);
        sourceY = Math.round((height - sourceHeight) / 2);
      }

      canvas.width = targetWidth;
      canvas.height = targetHeight;
      canvas.getContext("2d").drawImage(
        video,
        sourceX,
        sourceY,
        sourceWidth,
        sourceHeight,
        0,
        0,
        targetWidth,
        targetHeight
      );
      var dataUrl = canvas.toDataURL("image/jpeg", 0.7);
      if (dataUrl.indexOf("data:image/jpeg;base64,") !== 0 || dataUrl.length > MAX_DATA_URL_LENGTH) {
        input.value = "";
        setStatus(widget, "Foto inválida ou acima do limite.");
        return;
      }
      input.value = dataUrl;
      preview.src = dataUrl;
      setHidden(preview, false);
      setHidden(video, true);
      if (placeholder) {
        setHidden(placeholder, true);
      }
      captureButton.disabled = true;
      retakeButton.disabled = false;
      startButton.disabled = false;
      setStatus(widget, "Foto capturada.");
      stopStream(widget);
    });

    retakeButton.addEventListener("click", function () {
      input.value = "";
      preview.removeAttribute("src");
      setHidden(preview, true);
      if (placeholder) {
        setHidden(placeholder, false);
      }
      captureButton.disabled = true;
      retakeButton.disabled = true;
      setStatus(widget, "Foto removida da alteração atual.");
    });
  }

  document.querySelectorAll("[data-photo-widget]").forEach(setupWidget);
  window.addEventListener("beforeunload", function () {
    document.querySelectorAll("[data-photo-widget]").forEach(stopStream);
  });
}());
