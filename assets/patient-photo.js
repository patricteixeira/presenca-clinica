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

  function stopStream(widget) {
    var stream = widget._photoStream;
    if (!stream) {
      return;
    }
    stream.getTracks().forEach(function (track) {
      track.stop();
    });
    widget._photoStream = null;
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

    startButton.addEventListener("click", function () {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setStatus(widget, "Camera indisponivel neste navegador.");
        return;
      }
      navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: "user",
          width: { ideal: 480 },
          height: { ideal: 640 }
        }
      }).then(function (stream) {
        stopStream(widget);
        widget._photoStream = stream;
        video.srcObject = stream;
        setHidden(video, false);
        setHidden(preview, true);
        if (placeholder) {
          setHidden(placeholder, true);
        }
        captureButton.disabled = false;
        retakeButton.disabled = true;
        setStatus(widget, "Camera ativa.");
      }).catch(function () {
        setStatus(widget, "Nao foi possivel acessar a camera.");
      });
    });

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
        setStatus(widget, "Foto invalida ou acima do limite.");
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
      setStatus(widget, "Foto removida da alteracao atual.");
    });
  }

  document.querySelectorAll("[data-photo-widget]").forEach(setupWidget);
  window.addEventListener("beforeunload", function () {
    document.querySelectorAll("[data-photo-widget]").forEach(stopStream);
  });
}());
