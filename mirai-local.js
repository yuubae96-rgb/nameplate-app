(() => {
  if (!['127.0.0.1', 'localhost'].includes(location.hostname)) return;
  const input = document.getElementById('file');
  const panel = document.getElementById('miraiLocal');
  const button = document.getElementById('miraiLocalStart');
  const status = document.getElementById('miraiLocalStatus');
  const download = document.getElementById('miraiLocalDownload');
  const key = 'mirai-local-job';
  const pause = () => new Promise(resolve => setTimeout(resolve, 1500));
  async function poll(id) {
    for (;;) {
      const response = await fetch('/mirai-local/jobs/' + id, {cache: 'no-store'});
      if (!response.ok) throw new Error('処理情報を取得できませんでした。');
      const {state} = await response.json();
      if (state === 'completed') {
        download.href = '/mirai-local/jobs/' + id + '/video';
        download.hidden = false;
        status.textContent = 'カラー動画ができました。';
        return;
      }
      if (state === 'failed') throw new Error('カラー化に失敗しました。');
      status.textContent = 'サーバーでカラー化しています…';
      await pause();
    }
  }
  async function run(id) {
    button.disabled = true;
    download.hidden = true;
    download.removeAttribute('href');
    try {
      if (!id) {
        const file = input.files[0];
        if (!file) throw new Error('先に動画を選んでください。');
        status.textContent = '動画をアップロードしています…';
        const response = await fetch('/mirai-local/jobs', {
          method: 'POST', headers: {'X-Mirai-Local': '1'}, body: file,
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'アップロードに失敗しました。');
        id = result.jobId;
        localStorage.setItem(key, id);
      }
      await poll(id);
    } catch (error) {
      localStorage.removeItem(key);
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }
  fetch('/mirai-local/available').then(response => response.json()).then(config => {
    if (!config.available) return;
    panel.hidden = false;
    button.addEventListener('click', () => run(null));
    const id = localStorage.getItem(key);
    if (id && /^[a-f0-9]{32}$/.test(id)) run(id);
  }).catch(() => {});
})();
