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
  let resume = id !== null;
  const newJob = document.getElementById('miraiNewJob');
  newJob.onclick = () => {
    const address = new URL(location.href);
    address.searchParams.delete('miraiJob');
    location.href = address.href;
  };
  const progressPanel = document.getElementById('miraiCloudProgress');
  const progressBar = document.getElementById('miraiProgressBar');
  const progressLabel = document.getElementById('miraiProgressLabel');
  const lastCheck = document.getElementById('miraiLastCheck');
  const stageList = document.getElementById('miraiStageList');
  const backgroundNotice = document.getElementById('miraiBackground');
  const stages = [
    {id: 'preparing', label: '白黒映像の補正・場面分割', from: 0, to: 10},
    {id: 'references', label: '基準コマの彩色', from: 10, to: 70},
    {id: 'rendering', label: '物体追跡・彩色・動画の書き出し', from: 70, to: 95},
    {id: 'checking', label: '出力検査・クラウド保存', from: 95, to: 99},
  ];
  const stageRows = stages.map(stage => {
    const row = document.createElement('li');
    stageList.append(row);
    return row;
  });

  function showProgress(progress, completed = false) {
    progressPanel.hidden = false;
    const index = stages.findIndex(stage => stage.id === progress?.stage);
    const stage = stages[index];
    const measured = Number.isFinite(progress?.done) &&
      Number.isFinite(progress?.total) && progress.total > 0;
    const fraction = measured ? Math.max(0, Math.min(1, progress.done / progress.total)) : 0;
    const percent = completed ? 100 : stage ? Math.floor(stage.from + fraction * (stage.to - stage.from)) : null;
    if (percent === null) progressBar.removeAttribute('value');
    else progressBar.value = percent;
    progressLabel.textContent = percent === null ? '全体の進捗率は不明です' :
      completed ? '全体の進捗 100％' : '全体の進捗 約 ' + percent + '％';
    stageRows.forEach((row, i) => {
      const current = !completed && i === index;
      row.textContent = stages[i].label + (completed || i < index ? '（完了）' :
        current ? '（処理中）' : index < 0 ? '（状況不明）' : '（未開始）');
      if (current) row.setAttribute('aria-current', 'step');
      else row.removeAttribute('aria-current');
    });
    if (stage && !completed) {
      status.textContent = '工程 ' + (index + 1) + ' / ' + stages.length + '　' + stage.label +
        (measured && progress.total > 1 ? '　全体の基準画像・フレーム ' + progress.done + ' / ' + progress.total : '');
      if (Number.isFinite(progress.shot) && Number.isFinite(progress.shotTotal)) {
        status.textContent += ' ｜ 場面 ' + progress.shot + ' / ' + progress.shots +
          ' ｜ 基準画像 ' + progress.shotDone + ' / ' + progress.shotTotal + '枚';
      }
      if (Number.isFinite(progress.retryAt)) {
        status.textContent += ' ｜ 画像生成サービスの応答待ち・再試行中';
      }
    }
  }

  function waitForNextCheck() {
    return new Promise(resolve => {
      const refresh = () => {
        clearTimeout(timer);
        document.removeEventListener('visibilitychange', onVisibility);
        window.removeEventListener('online', refresh);
        resolve();
      };
      const onVisibility = () => {
        if (!document.hidden) refresh();
      };
      const timer = setTimeout(refresh, 4000);
      document.addEventListener('visibilitychange', onVisibility);
      window.addEventListener('online', refresh);
    });
  }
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
        clearTimeout(metadataTimeout);
        URL.revokeObjectURL(objectUrl);
        video.removeAttribute('src');
        video.load();
        resolve(Number.isFinite(value) && value > 0 ? value : 0);
      };
      video.preload = 'metadata';
      video.onloadedmetadata = () => finish(video.duration);
      video.onerror = () => finish(0);
      const metadataTimeout = setTimeout(() => finish(0), 5000);
      video.src = objectUrl;
    });
  }

  function saveEstimate() {
    if (!id || !jobStartedAt) return;
    try {
      localStorage.setItem(estimateStorageKey(id), JSON.stringify({startedAt: jobStartedAt, durationSeconds: videoDurationSeconds}));
    } catch {}
  }

  function restoreEstimate() {
    if (!id) return;
    try {
      const saved = JSON.parse(localStorage.getItem(estimateStorageKey(id)) || sessionStorage.getItem(estimateStorageKey(id)) || 'null');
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
    eta.textContent = finishAt && finishAt <= Date.now()
      ? '動画尺からの終了目安を過ぎました。新しい終了見込みは未確定です。'
      : finishAt
      ? '予想終了時刻（概算）: ' + new Date(finishAt).toLocaleTimeString('ja-JP', {hour:'2-digit', minute:'2-digit'}) + '　' + source
      : '予想終了時刻: 動画尺・クラウド側の予測時間が取得できず算出できません。';
  }
  panel.hidden = false;
  if (resume) {
    start.textContent = '処理状況を確認する';
    status.textContent = 'アクセスキーを入力すると、この動画の処理状況を確認できます。';
  }

  async function request(path, options = {}) {
    const reply = await fetch(endpoint + path, {
      ...options, headers: {...options.headers, Authorization: 'Bearer ' + key},
      cache: 'no-store',
    });
    if (!reply.ok) throw new Error('サーバーへの接続に失敗しました（HTTP ' + reply.status + '）');
    return reply;
  }

  const gallery = document.getElementById('referenceGallery');
  const shotSelect = document.getElementById('referenceShot');
  const galleryStatus = document.getElementById('referenceGalleryStatus');
  const referenceGrid = document.getElementById('referenceGrid');
  const zoom = document.getElementById('referenceZoom');
  const zoomImage = document.getElementById('referenceZoomImage');
  const zoomCaption = document.getElementById('referenceZoomCaption');
  const cards = new Map();
  let galleryRequest;
  let galleryRefreshAt = 0;
  let galleryShots = [];
  let gallerySupported;
  let displayedShot;
  const referencePath = () => '/jobs/' + id + '/references';

  function showShot() {
    const shot = galleryShots.find(item => String(item.shot) === shotSelect.value);
    if (displayedShot !== shot?.shot) {
      referenceGrid.replaceChildren();
      for (const card of cards.values()) {
        referenceObserver.unobserve(card.figure);
        if (card.url) URL.revokeObjectURL(card.url);
      }
      cards.clear();
      displayedShot = shot?.shot;
    }
    if (!shot) return;
    const accepted = shot.images.filter(image => image.accepted).length;
    const total = shot.planned === null ? '' : ' / ' + shot.planned;
    galleryStatus.textContent = '彩色済み ' + shot.images.length + total + '枚 · 採用済み ' + accepted + '枚';

    for (const reference of shot.images) {
      const cardKey = reference.name.match(/^shot-\d+-frame-\d+/)?.[0];
      if (!cardKey || cards.get(cardKey)?.name === reference.name) continue;
      const previous = cards.get(cardKey);
      if (previous) {
        referenceObserver.unobserve(previous.figure);
        if (previous.url) URL.revokeObjectURL(previous.url);
      }
      const figure = document.createElement('figure');
      const button = document.createElement('button');
      const image = document.createElement('img');
      const caption = document.createElement('figcaption');
      const label = 'フレーム ' + (reference.frame + 1) +
        (reference.accepted ? ' · 採用済み' : ' · 採用前');
      image.alt = label;
      image.decoding = 'async';
      button.type = 'button';
      button.className = 'referenceImage';
      button.disabled = true;
      button.append(image);
      caption.textContent = label + ' · 読み込み中';
      figure.append(button, caption);
      if (previous) previous.figure.replaceWith(figure);
      else {
        const next = [...cards.keys()].sort().find(key => key > cardKey);
        referenceGrid.insertBefore(figure, next ? cards.get(next).figure : null);
      }
      const card = {name: reference.name, figure};
      cards.set(cardKey, card);
      referenceObserver.observe(figure);
      card.load = async () => {
        try {
          const response = await request(referencePath() + '/' + encodeURIComponent(reference.name));
          const blob = await response.blob();
          if (cards.get(cardKey) !== card) return;
          card.url = URL.createObjectURL(blob);
          image.src = card.url;
          caption.textContent = label;
          button.disabled = false;
          button.onclick = () => {
            zoomImage.src = card.url;
            zoomCaption.textContent = label;
            zoom.showModal();
          };
        } catch {
          if (cards.get(cardKey) !== card) return;
          caption.textContent = label + ' · 再読み込み';
          button.disabled = false;
          button.textContent = '画像を再読み込み';
          button.onclick = () => {
            button.replaceChildren(image);
            button.disabled = true;
            card.load();
          };
        }
      };
    }
  }

  const referenceObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      referenceObserver.unobserve(entry.target);
      const card = [...cards.values()].find(item => item.figure === entry.target);
      card?.load();
    }
  }, {rootMargin: '120px'});

  async function refreshGallery(force = false) {
    if (gallerySupported === false || !id || galleryRequest ||
        (gallerySupported && !gallery.open && !force) ||
        (!force && Date.now() < galleryRefreshAt)) return;
    galleryRefreshAt = Date.now() + 12_000;
    galleryRequest = request(referencePath());
    try {
      const {shots} = await (await galleryRequest).json();
      gallerySupported = true;
      gallery.hidden = false;
      const selected = shotSelect.value;
      galleryShots = shots;
      shotSelect.replaceChildren(...shots.map(shot => {
        const option = document.createElement('option');
        option.value = String(shot.shot);
        const time = seconds => new Date(seconds * 1000).toISOString().slice(11, 19);
        const range = Number.isFinite(shot.startSeconds) && Number.isFinite(shot.endSeconds)
          ? '（' + time(shot.startSeconds) + '〜' + time(shot.endSeconds) + '）' : '';
        option.textContent = '場面 ' + (shot.shot + 1) + ' ' + range;
        return option;
      }));
      if (shots.some(shot => String(shot.shot) === selected)) shotSelect.value = selected;
      shotSelect.disabled = shots.length === 0;
      if (!shots.length) galleryStatus.textContent = '基準画像の準備を待っています。';
      showShot();
    } catch (error) {
      if (!gallerySupported && error.message.includes('HTTP 404')) {
        gallerySupported = false;
        return;
      }
      galleryStatus.textContent = '基準画像を取得できませんでした。時間をおいて開き直してください。';
    } finally {
      galleryRequest = null;
    }
  }

  shotSelect.onchange = showShot;
  gallery.ontoggle = () => {
    if (gallery.open) {
      if (!galleryShots.length) galleryStatus.textContent = '基準画像を取得しています…';
      refreshGallery(true);
    }
  };

  const stopJob = document.getElementById('miraiStopJob');
  const purgeJob = document.getElementById('miraiPurgeJob');
  const manageJobs = document.getElementById('miraiManageJobs');
  const purgeHistory = document.getElementById('miraiPurgeHistory');
  const controlsStatus = document.getElementById('miraiControlsStatus');
  let controlsAvailable;
  let currentState;

  function showControls() {
    stopJob.hidden = !controlsAvailable || currentState !== 'running';
    purgeJob.hidden = !controlsAvailable || !['completed', 'failed', 'cancelled'].includes(currentState);
  }

  async function checkControls() {
    try {
      const response = await request('/job-controls');
      const capabilities = await response.json();
      controlsAvailable = capabilities.cancel === true && capabilities.purge === true;
    } catch {
      controlsAvailable = false;
    }
    showControls();
  }

  async function controlAction(button, action) {
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      controlsStatus.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  manageJobs.onclick = () => controlAction(manageJobs, async () => {
    key = keyInput.value.trim();
    if (!key) throw new Error('クラウド処理のアクセスキーを入力してください。');
    await checkControls();
    purgeHistory.hidden = !controlsAvailable;
    controlsStatus.textContent = controlsAvailable
      ? '削除の対象は完了・失敗・中止済みのジョブです。実行中の動画は中止完了後に削除できます。'
      : 'クラウドの管理機能に接続できませんでした。クラウド側の更新とアクセスキーをご確認ください。';
  });

  stopJob.onclick = () => controlAction(stopJob, async () => {
    if (!window.confirm('この動画のカラー化を中止しますか？')) return;
    await request('/jobs/' + id + '/cancel', {method: 'POST'});
    controlsStatus.textContent = '中止をリクエストしました。実行中の工程が止まるまでお待ちください。';
    stopJob.hidden = true;
  });

  purgeJob.onclick = () => controlAction(purgeJob, async () => {
    if (!window.confirm('この動画のアップロード元、基準画像、完成動画をクラウドからすべて削除しますか？')) return;
    await request('/jobs/' + id, {method: 'DELETE'});
    clearPurgedJob();
  });

  purgeHistory.onclick = () => controlAction(purgeHistory, async () => {
    if (!window.confirm('終了した全ジョブのアップロード元、基準画像、完成動画をクラウドから削除しますか？')) return;
    const response = await request('/jobs', {method: 'DELETE'});
    const {deleted, skipped} = await response.json();
    if (['completed', 'failed', 'cancelled'].includes(currentState)) clearPurgedJob();
    controlsStatus.textContent = '削除済み ' + deleted + '件。実行中などで対象外 ' + skipped + '件。';
  });

  function clearPurgedJob() {
    if (id) {
      try {
        localStorage.removeItem(estimateStorageKey(id));
        sessionStorage.removeItem(estimateStorageKey(id));
      } catch {}
    }
    const address = new URL(location.href);
    address.searchParams.delete('miraiJob');
    history.replaceState(null, '', address);
    id = null;
    resume = false;
    currentState = 'deleted';
    result.hidden = true;
    gallery.hidden = true;
    gallery.open = false;
    gallerySupported = undefined;
    galleryShots = [];
    showShot();
    progressPanel.hidden = true;
    lastCheck.textContent = '';
    estimateReset();
    showControls();
    start.textContent = '未来カラーでカラー化を始める';
    status.textContent = 'この動画のクラウドデータを削除しました。';
  }

  function estimateReset() {
    jobStartedAt = 0;
    videoDurationSeconds = 0;
    eta.hidden = true;
  }

  start.onclick = async () => {
    const file = fileInput.files[0];
    key = keyInput.value.trim();
    if (!key || (!resume && !file)) {
      status.textContent = resume ? 'アクセスキーを入力してください。' : '動画とサーバーのアクセスキーを入力してください。';
      return;
    }
    start.disabled = true;
    result.hidden = true;
    newJob.hidden = true;
    try {
      if (!resume) {
        videoDurationSeconds = await readVideoDuration(file);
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
        resume = true;
        const address = new URL(location.href);
        address.searchParams.set('miraiJob', id);
        history.replaceState(null, '', address);
        start.textContent = 'クラウド処理の状態を確認する';
        await request('/jobs/' + id + '/start', {method: 'POST'});
        jobStartedAt = Date.now();
        saveEstimate();
        backgroundNotice.hidden = false;
      }
      status.textContent = 'カラー化の状態を確認しています…';
      checkControls();
      for (;;) {
        const jobInfo = await (await request('/jobs/' + id)).json();
        const state = jobInfo.state;
        currentState = state;
        showControls();
        lastCheck.textContent = 'クラウドへの最終照会 ' + new Date().toLocaleTimeString('ja-JP');
        if (!jobStartedAt) restoreEstimate();
        updateEta(jobInfo);
        if (state === 'failed') {
          newJob.hidden = false;
          const failedStage = stages.find(stage => stage.id === jobInfo.failure?.stage);
          const httpStatus = jobInfo.failure?.httpStatus;
          throw new Error('カラー化処理が失敗しました。' +
            (failedStage ? ' 停止工程は「' + failedStage.label + '」です。' : '') +
            (Number.isInteger(httpStatus) ? ' HTTP ' + httpStatus : ''));

        }
        if (state === 'completed') {
          refreshGallery(true);
          break;
        }
        if (state === 'cancelled' || state === 'deleted') {
          newJob.hidden = false;
          throw new Error(state === 'cancelled' ? '処理は中止されました。' : '完成動画は削除されました。');
        }
        if (state === 'uploaded') {
          await request('/jobs/' + id + '/start', {method: 'POST'});
          jobStartedAt = Date.now();
          saveEstimate();
        } else if (state === 'running') {
          backgroundNotice.hidden = false;
          status.textContent = 'クラウドへの処理依頼は受付済みです。工程データが届いていないため、進行中か停止中かは確認できません。';
          showProgress(jobInfo.progress);
          if (Number.isFinite(jobInfo.progress?.updatedAt)) {
            lastCheck.textContent += ' ｜ 工程データ更新 ' +
              new Date(jobInfo.progress.updatedAt * 1000).toLocaleTimeString('ja-JP');
          }
          refreshGallery();
        } else if (state === 'cancelling') {
          status.textContent = '処理の中止を待っています…';
        }
        await waitForNextCheck();
      }
      showProgress(null, true);
      backgroundNotice.hidden = true;
      result.hidden = false;
      newJob.hidden = false;
      if (eta) eta.hidden = true;
      status.textContent = 'カラー動画ができました。';
    } catch (error) {
      if (eta) eta.hidden = true;
      backgroundNotice.hidden = true;
      if (error instanceof TypeError || error.message.startsWith('サーバーへの接続に失敗')) {
        progressPanel.hidden = true;
        status.textContent = 'クラウドとの通信を確認できませんでした。' + error.message;
      } else {
        status.textContent = error.message;
      }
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
