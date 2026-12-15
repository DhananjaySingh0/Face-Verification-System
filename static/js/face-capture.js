/*
 * FaceCamera - camera preview + still capture.
 * Needs HTTPS (or http://localhost) - browsers block the camera on plain http.
 * The capture is a plain JPEG; this is NOT liveness detection.
 */
(function () {
  'use strict';

  function FaceCamera(opts) {
    this.video = opts.video;
    this.canvas = opts.canvas;
    this.facing = opts.facing || 'user';   // 'user' = front camera, 'environment' = rear
    this.maxSide = opts.maxSide || 1280;
    this.stream = null;
  }

  FaceCamera.prototype.start = async function () {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error('Camera is not available. Use HTTPS (or localhost) and a modern browser.');
    }
    this.stop();
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: this.facing }, width: { ideal: 1280 }, height: { ideal: 960 } },
        audio: false
      });
    } catch (e) {
      if (e && e.name === 'NotAllowedError') throw new Error('Camera permission was denied. Allow it in the browser.');
      if (e && e.name === 'NotFoundError') throw new Error('No camera found.');
      throw new Error('Could not start the camera.');
    }
    this.video.srcObject = this.stream;
    this.video.classList.toggle('mirror', this.facing === 'user');
    await this.video.play();
  };

  FaceCamera.prototype.stop = function () {
    if (this.stream) {
      this.stream.getTracks().forEach(function (t) { t.stop(); });
      this.stream = null;
    }
    this.video.srcObject = null;
  };

  /** @returns {Promise<Blob>} JPEG blob, longest side <= maxSide, not mirrored. */
  FaceCamera.prototype.capture = function () {
    var self = this;
    return new Promise(function (resolve, reject) {
      var w = self.video.videoWidth, h = self.video.videoHeight;
      if (!w || !h) { reject(new Error('Camera is not ready yet.')); return; }
      var scale = Math.min(1, self.maxSide / Math.max(w, h));
      self.canvas.width = Math.round(w * scale);
      self.canvas.height = Math.round(h * scale);
      self.canvas.getContext('2d').drawImage(self.video, 0, 0, self.canvas.width, self.canvas.height);
      self.canvas.toBlob(function (b) {
        if (b) resolve(b); else reject(new Error('Could not capture the image.'));
      }, 'image/jpeg', 0.9);
    });
  };


  window.FaceCamera = FaceCamera;
})();
