(() => {
  const endpoint = document.querySelector('meta[name="mirai-cloud-endpoint"]')?.content;
  if (!endpoint || !/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)?\.run\.app$/.test(endpoint)) return;
  const panel = document.getElementById('miraiCloud');
  const start = document.getElementById('miraiCloudStart');
  const status = document.getElementById('miraiCloudStatus');
  const eta = document.getElementById('miraiCloudEta');
  const result = document.getElementById('miraiCloudDownload');
  const fileInput = document.getElementById('file');
  const keyInput = document.getElementById('miraiCloudKey');
  const savedJob = new URLSearchParams(location.search).get('miraiJob');
  let id = /^[a-f0-9]{32}$/.test(savedJob ?? '') ? savedJob : null;
  const resume = id !== null;
  let key;
  let videoDurationSeconds = 0;
  let jobStartedAt = 0;
  const estimateStorageKey = jobId => 'miraiEta:' + jobId;

  async function readVideoDuration(file) {
    return new Promise(resolve => {
      const video = document.createElement('video');
      const objectUrl = URL.createObjectURL(file);
      let finished = false;
      const finish = value => {
        if (finished) return;
        finished = true;
        URL.revokeObjectURL(objectUrl);
        video.removeAttribute('src');
        video.load();
        resolve(Number.isFinite(value) && value > 0 ? value : 0);
      };
      video.preload = 'metadata';
      video.onloadedmetadata = () => finish(video.duration);
      video.onerror = () => finish(0);
      video.src = objectUrl;
    });
  }

  function saveEstimate() {
    if (!id || !jobStartedAt) return;
    try {
      sessionStorage.setItem(estimateStorageKey(id), JSON.stringify({startedAt: jobStartedAt, durationSeconds: videoDurationSeconds}));
    } catch {}
  }

  function restoreEstimate() {
    if (!id) return;
    try {
      const saved = JSON.parse(sessionStorage.getItem(estimateStorageKey(id)) || 'null');
      if (saved && Number.isFinite(saved.startedAt)) jobStartedAt = saved.startedAt;
      if (saved && Number.isFinite(saved.durationSeconds)) videoDurationSeconds = saved.durationSeconds;
    } catch {}
  }

  function updateEta(jobInfo = {}) {
    if (!eta) return;
    const serverTime = jobInfo.estimatedCompletionAt || jobInfo.estimated_completion_at || jobInfo.etaAt;
    const serverDate = serverTime ? new Date(serverTime) : null;
    const etaSeconds = Number(jobInfo.etaSeconds ?? jobInfo.remainingSeconds ?? jobInfo.estimatedSeconds);
    let finishAt = serverDate && Number.isFinite(serverDate.getTime()) ? serverDate.getTime() : 0;
    let source = 'クラウド側の予測';
    if (!finishAt && Number.isFinite(etaSeconds) && etaSeconds > 0) {
      finishAt = Date.now() + etaSeconds * 1000;
    }
    if (!finishAt && jobStartedAt && videoDurationSeconds > 0) {
      // Provisional client-side estimate: 10x video duration, with a 10-minute minimum.
      finishAt = jobStartedAt + Math.max(10 * 60 * 1000, videoDurationSeconds * 10 * 1000);
      source = '動画尺からの仮目安';
    }
    eta.hidden = false;
    eta.textContent = finishAt
      ? '予想終了時刻（概算）: ' + new Date(finishAt).toLocaleTimeString('ja-JP', {hour:'2-digit', minute:'2-digit'}) + '　' + source
      : '予想終了時刻: 動画尺・クラウド側の予測時間が取得できず算出できません。';
  }
  panel.hidden = false;
  if (resume) {
    start.textContent = '処理済みの動画を確認する';
    status.textContent = 'アクセスキーを入力すると、保存済み動画の状態を確認できます。';
  }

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
    if (!resume && file) videoDurationSeconds = await readVideoDuration(file);
    key = keyInput.value.trim();
    if (!key || (!resume && !file)) {
      status.textContent = resume ? 'アクセスキーを入力してください。' : '動画とサーバーのアクセスキーを入力してください。';
      return;
    }
    start.disabled = true;
    result.hidden = true;
    try {
      if (!resume) {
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
        jobStartedAt = Date.now();
        saveEstimate();
        const address = new URL(location.href);
        address.searchParams.set('miraiJob', id);
        history.replaceState(null, '', address);
      }
      status.textContent = 'カラー化の状態を確認しています…';
      for (;;) {
        const jobInfo = await (await request('/jobs/' + id)).json();
        const state = jobInfo.state;
        if (!jobStartedAt) restoreEstimate();
        updateEta(jobInfo);
        if (state === 'failed') throw new Error('カラー化処理が失敗しました。');
        if (state === 'completed') break;
        if (state === 'uploaded') throw new Error('動画は保存されていますが、処理は未開始です。');
        await new Promise(resolve => setTimeout(resolve, 4000));
      }
      result.hidden = false;
      if (eta) eta.hidden = true;
      status.textContent = 'カラー動画ができました。';
    } catch (error) {
      if (eta) eta.hidden = true;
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
