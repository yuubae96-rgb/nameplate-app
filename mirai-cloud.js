+(() => {
  const endpoint = document.querySelector('meta[name="mirai-cloud-endpoint"]')?.content;
  if (!endpoint || !/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)?\.run\.app$/.test(endpoint)) return;
  const panel = document.getElementById('miraiCloud');
  const start = document.getElementById('miraiCloudStart');
  const status = document.getElementById('miraiCloudStatus');
  const result = document.getElementById('miraiCloudDownload');
  const fileInput = document.getElementById('file');
  const keyInput = document.getElementById('miraiCloudKey');
  const savedJob = new URLSearchParams(location.search).get('miraiJob');
  let id = /^[a-f0-9]{32}$/.test(savedJob ?? '') ? savedJob : null;
  const resume = id !== null;
  let key;
  panel.hidden = false;
  if (resume) {
    start.textContent = '�����ς݂̓�����m�F����';
    status.textContent = '�A�N�Z�X�L�[����͂���ƁA�ۑ��ςݓ���̏�Ԃ��m�F�ł��܂��B';
  }

  async function request(path, options = {}) {
    const reply = await fetch(endpoint + path, {
      ...options, headers: {...options.headers, Authorization: 'Bearer ' + key},
      cache: 'no-store',
    });
    if (!reply.ok) throw new Error('�T�[�o�[�ւ̐ڑ��Ɏ��s���܂����iHTTP ' + reply.status + '�j');
    return reply;
  }

  start.onclick = async () => {
    const file = fileInput.files[0];
    key = keyInput.value.trim();
    if (!key || (!resume && !file)) {
      status.textContent = resume ? '�A�N�Z�X�L�[����͂��Ă��������B' : '����ƃT�[�o�[�̃A�N�Z�X�L�[����͂��Ă��������B';
      return;
    }
    start.disabled = true;
    delete status.dataset.quality;
    result.hidden = true;
    try {
      if (!resume) {
        status.textContent = '�A�b�v���[�h����������Ă��܂��c';
        const response = await request('/jobs', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({size: file.size}),
        });
        const {jobId, uploadUrl} = await response.json();
        if (!/^[a-f0-9]{32}$/.test(jobId)) throw new Error('�����ԍ�������������܂���B');
        if (new URL(uploadUrl).origin !== 'https://storage.googleapis.com') {
          throw new Error('�A�b�v���[�h�悪����������܂���B');
        }
        status.textContent = '������A�b�v���[�h���Ă��܂��c';
        const upload = await fetch(uploadUrl, {
          method: 'PUT', headers: {'Content-Type': 'application/octet-stream'}, body: file,
        });
        if (!upload.ok) throw new Error('������A�b�v���[�h�ł��܂���ł����B');
        id = jobId;
        await request('/jobs/' + id + '/start', {method: 'POST'});
        const address = new URL(location.href);
        address.searchParams.set('miraiJob', id);
        history.replaceState(null, '', address);
      }
      status.textContent = '�J���[���̏�Ԃ��m�F���Ă��܂��c';
      for (;;) {
        const {state, qualityReportAvailable} = await (await request('/jobs/' + id)).json();
        if (state === 'failed') throw new Error('�J���[�����������s���܂����B');
        if (state === 'completed') {
          if (qualityReportAvailable) {
            const report = await (await request('/jobs/' + id + '/quality')).json();
            status.dataset.quality = report.automatic_checks_passed ? 'passed' : 'unverified';
          }
          break;
        }
        if (state === 'uploaded') throw new Error('����͕ۑ�����Ă��܂����A�����͖��J�n�ł��B');
        await new Promise(resolve => setTimeout(resolve, 4000));
      }
      result.hidden = false;
      status.textContent = status.dataset.quality === 'passed'
        ? '����������ʉ߂��܂����B�����ۑ����ĐF�Ɨ֊s���m�F���Ă��������B'
        : '�J���[�����ۑ��ł��܂��B�����������ʂ͖��m�F�̂��߁A�F�Ɨ֊s���m�F���Ă��������B';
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

