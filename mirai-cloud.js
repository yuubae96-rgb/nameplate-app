(() => {
  const endpoint = document.querySelector('meta[name="mirai-cloud-endpoint"]')?.content;
  if (!endpoint || !/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)?\.run\.app$/.test(endpoint)) return;
  const panel = document.getElementById('miraiCloud');
  const start = document.getElementById('miraiCloudStart');
  const status = document.getElementById('miraiCloudStatus');
  const result = document.getElementById('miraiCloudDownload');
  const fileInput = document.getElementById('file');
  const keyInput = document.getElementById('miraiCloudKey');
  let id;
  let key;
  panel.hidden = false;

  async function request(path, options = {}) {
    const reply = await fetch(endpoint + path, {
      ...options, headers: {...options.headers, Authorization: 'Bearer ' + key},
      cache: 'no-store',
    });
    if (!reply.ok) throw new Error('サーバーへの接続に失敗しました（HTTP ' + reply.status + '）');
    return reply;
  }

  start.onclick = async () => {
    const file = fileInput.files[0];
    key = keyInput.value.trim();
    if (!file || !key) {
      status.textContent = '動画とサーバーのアクセスキーを入力してください。';
      return;
    }
    start.disabled = true;
    result.hidden = true;
    try {
      status.textContent = 'アップロード先を準備しています…';
      const response = await request('/jobs', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({size: file.size}),
      });
      const {jobId, uploadUrl} = await response.json();
      if (!/^[a-f0-9]{32}$/.test(jobId)) throw new Error('処理番号が正しくありません。');
      if (new URL(uploadUrl).origin !== 'https://storage.googleapis.com') {
        throw new Error('アップロード先が正しくありません。');
      }
      status.textContent = '動画をアップロードしています…';
      const upload = await fetch(uploadUrl, {
        method: 'PUT', headers: {'Content-Type': 'application/octet-stream'}, body: file,
      });
      if (!upload.ok) throw new Error('動画をアップロードできませんでした。');
      id = jobId;
      await request('/jobs/' + id + '/start', {method: 'POST'});
      status.textContent = 'カラー化しています…';
      for (;;) {
        await new Promise(resolve => setTimeout(resolve, 4000));
        const {state} = await (await request('/jobs/' + id)).json();
        if (state === 'failed') throw new Error('カラー化処理が失敗しました。');
        if (state === 'completed') break;
      }
      result.hidden = false;
      status.textContent = 'カラー動画ができました。';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      start.disabled = false;
    }
  };

  result.onclick = async () => {
    result.disabled = true;
    try {
      const blob = await (await request('/jobs/' + id + '/video')).blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'mirai-color.mp4';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      result.disabled = false;
    }
  };
})();
