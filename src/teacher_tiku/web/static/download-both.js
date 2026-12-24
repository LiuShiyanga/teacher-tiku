/* 一次点击下载空白试卷与参考答案两份独立 .docx（feature 006）。
 * 单次 HTTP 响应只能返回一份文件，所以这里对同一点击依次触发两个下载链接；
 * 浏览器拦截多文件下载时，页面上的「单独下载」入口可逐份下载。 */
(function () {
  function triggerDownload(url) {
    var link = document.createElement("a");
    link.href = url;
    link.download = "";
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || typeof target.closest !== "function") {
      return;
    }
    var trigger = target.closest("[data-download-both]");
    if (!trigger) {
      return;
    }
    var blankUrl = trigger.getAttribute("data-blank-url");
    var answerUrl = trigger.getAttribute("data-answer-url");
    if (!blankUrl || !answerUrl) {
      return;
    }
    event.preventDefault();
    triggerDownload(blankUrl);
    window.setTimeout(function () {
      triggerDownload(answerUrl);
    }, 160);
  });
})();
