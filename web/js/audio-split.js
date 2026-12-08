(function () {
  "use strict";

  var file = null;
  var buffer = null;
  var parts = [];
  var $ = function (id) { return document.getElementById(id); };

  function isSupportedFile(candidate) {
    return candidate && /\.(mp3|wav|wave)$/i.test(candidate.name || "");
  }

  function formatTime(seconds) {
    var s = Math.max(0, Math.round(Number(seconds) || 0));
    var h = Math.floor(s / 3600); s %= 3600;
    var m = Math.floor(s / 60); var sec = s % 60;
    return (h ? h + ":" : "") + (m < 10 ? "0" : "") + m + ":" + (sec < 10 ? "0" : "") + sec;
  }

  function setStatus(text, kind) {
    var el = $("splitStatus");
    el.textContent = text || "";
    el.className = "status " + (kind || "");
  }

  function durationSeconds() {
    return Math.max(0, Number($("splitMinutes").value) * 60 + Number($("splitSeconds").value));
  }

  function updateSummary() {
    var duration = durationSeconds();
    $("splitPartCount").textContent = "Số phần: " + (buffer && duration ? Math.ceil(buffer.duration / duration) : "—");
    $("btnSplitStart").disabled = !buffer || !duration || parts.length > 0;
  }

  function choose(fileValue) {
    if (!fileValue) return;
    if (!isSupportedFile(fileValue)) {
      setStatus("Chỉ nhận file .mp3, .wav hoặc .wave.", "warn");
      return;
    }
    file = fileValue; buffer = null; parts.forEach(revokePart); parts = [];
    $("splitList").innerHTML = ""; $("splitEmpty").hidden = false;
    $("btnSplitDownloadAll").disabled = true;
    $("splitFileName").textContent = file.name + " · đang đọc…";
    $("splitSourceDuration").textContent = "Thời lượng file: đang đọc…";
    setStatus("Đang giải mã file trên máy…", "live");
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) { setStatus("Thiết bị không hỗ trợ giải mã âm thanh trong trình duyệt này.", "warn"); return; }
    var ctx = new Ctx();
    file.arrayBuffer().then(function (data) { return ctx.decodeAudioData(data); }).then(function (decoded) {
      buffer = decoded;
      $("splitFileName").textContent = file.name;
      $("splitSourceDuration").textContent = "Thời lượng file: " + formatTime(buffer.duration);
      setStatus("Đã đọc file. Chọn thời lượng mỗi phần rồi bấm Tách file.", "ok");
      updateSummary();
    }).catch(function () {
      setStatus("Không đọc được file này. Hãy thử WAV hoặc MP3 mà thiết bị hỗ trợ.", "warn");
      $("splitFileName").textContent = file.name + " · không đọc được";
    }).then(function () { if (ctx.close) ctx.close(); });
  }

  function encodeWav(audio, start, end) {
    var channels = audio.numberOfChannels, rate = audio.sampleRate;
    var frames = end - start, bytes = 44 + frames * channels * 2;
    var out = new ArrayBuffer(bytes), view = new DataView(out), pos = 0;
    function str(s) { for (var i = 0; i < s.length; i++) view.setUint8(pos++, s.charCodeAt(i)); }
    function u16(n) { view.setUint16(pos, n, true); pos += 2; }
    function u32(n) { view.setUint32(pos, n, true); pos += 4; }
    str("RIFF"); u32(bytes - 8); str("WAVE"); str("fmt "); u32(16); u16(1); u16(channels);
    u32(rate); u32(rate * channels * 2); u16(channels * 2); u16(16); str("data"); u32(bytes - 44);
    var data = []; for (var c = 0; c < channels; c++) data[c] = audio.getChannelData(c);
    for (var i = start; i < end; i++) for (var ch = 0; ch < channels; ch++) {
      var sample = Math.max(-1, Math.min(1, data[ch][i] || 0));
      view.setInt16(pos, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true); pos += 2;
    }
    return new Blob([out], { type: "audio/wav" });
  }

  function revokePart(part) { if (part && part.url) URL.revokeObjectURL(part.url); }
  function download(part) {
    var a = document.createElement("a"); a.href = part.url; a.download = part.name; document.body.appendChild(a); a.click(); a.remove();
  }

  function split() {
    var seconds = durationSeconds();
    if (!buffer || !seconds) return;
    var button = $("btnSplitStart"), step = Math.max(1, Math.floor(seconds * buffer.sampleRate));
    button.disabled = true; $("splitProgress").hidden = false; setStatus("Đang tạo các file WAV…", "live");
    parts.forEach(revokePart); parts = []; $("splitList").innerHTML = ""; $("splitEmpty").hidden = true;
    for (var start = 0, index = 0; start < buffer.length; start += step, index++) {
      var end = Math.min(buffer.length, start + step), blob = encodeWav(buffer, start, end);
      parts.push({ name: file.name.replace(/\.[^.]+$/, "") + "_part_" + String(index + 1).padStart(3, "0") + ".wav", blob: blob, url: URL.createObjectURL(blob), duration: (end - start) / buffer.sampleRate });
    }
    renderParts(); setStatus("Đã tách xong " + parts.length + " phần. Dữ liệu vẫn chỉ ở trên thiết bị này.", "ok");
    $("splitProgress").hidden = true; $("btnSplitDownloadAll").disabled = false;
  }

  function renderParts() {
    $("splitList").innerHTML = parts.map(function (part, i) {
      return "<li><span><strong>Phần " + (i + 1) + "</strong><small>" + part.name + " · " + formatTime(part.duration) + " · " + Math.ceil(part.blob.size / 1024) + " KB</small></span><button type=\"button\" class=\"ghost\" data-part=\"" + i + "\">Tải xuống</button></li>";
    }).join("");
  }

  function clear() { file = null; buffer = null; parts.forEach(revokePart); parts = []; $("splitFile").value = ""; $("splitFileName").textContent = "Chỉ nhận file .mp3, .wav hoặc .wave"; $("splitSourceDuration").textContent = "Thời lượng file: —"; $("splitPartCount").textContent = "Số phần: —"; $("splitList").innerHTML = ""; $("splitEmpty").hidden = false; $("btnSplitDownloadAll").disabled = true; $("btnSplitStart").disabled = true; setStatus("", ""); }

  document.addEventListener("DOMContentLoaded", function () {
    var input = $("splitFile"), drop = $("splitDrop");
    input.addEventListener("change", function () { choose(this.files && this.files[0]); });
    [$("splitMinutes"), $("splitSeconds")].forEach(function (el) { el.addEventListener("input", updateSummary); });
    $("btnSplitStart").addEventListener("click", split); $("btnSplitClear").addEventListener("click", clear);
    drop.addEventListener("dragover", function (e) { e.preventDefault(); drop.classList.add("is-over"); });
    drop.addEventListener("dragleave", function () { drop.classList.remove("is-over"); });
    drop.addEventListener("drop", function (e) { e.preventDefault(); drop.classList.remove("is-over"); choose(e.dataTransfer.files && e.dataTransfer.files[0]); });
    drop.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    $("splitList").addEventListener("click", function (e) { var b = e.target.closest("[data-part]"); if (b) download(parts[Number(b.dataset.part)]); });
    $("btnSplitDownloadAll").addEventListener("click", function () { parts.forEach(function (part, i) { setTimeout(function () { download(part); }, i * 180); }); });
  });
})();
