const get = (id) => document.getElementById(id);
const apiBase = new URL('../api/v1/', document.currentScript.src);
const voices = get('voice');
const referenceAudio = get('reference-audio');
const speed = get('speed');
let audioUrl;

function status(id, message, error = false) {
  const element = get(id);
  element.textContent = message;
  element.dataset.error = error;
}

async function request(path, options = {}) {
  const response = await fetch(new URL(path, apiBase), options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === 'string' ? body.detail : `请求失败（${response.status}）`;
    throw new Error(detail);
  }
  return response;
}

function submit(id, statusId, pending, handler) {
  get(id).addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    status(statusId, pending);
    try {
      await handler(form);
    } catch (error) {
      status(statusId, error.message, true);
    } finally {
      button.disabled = false;
    }
  });
}

async function loadVoices() {
  const response = await request('voices');
  const catalog = await response.json();
  if (!catalog.length) {
    voices.replaceChildren(new Option('暂无音色', ''));
    return;
  }
  voices.replaceChildren(...catalog.map((voice) => new Option(voice.label, voice.id)));
  updateReferenceChoice();
}

loadVoices().catch((error) => {
  voices.replaceChildren(new Option('音色加载失败', ''));
  status('tts-status', error.message, true);
});

submit('asr', 'asr-status', '正在转录，首次请求需加载模型…', async (form) => {
  get('transcription').hidden = true;
  const response = await request('transcribe', { method: 'POST', body: new FormData(form) });
  const transcript = await response.json();
  get('transcript').value = transcript.text;
  get('transcription').hidden = false;
  status('asr-status', transcript.text ? `已转录 ${transcript.duration.toFixed(1)} 秒音频` : '没有检测到可转录的语音。');
});

get('download-text').addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([get('transcript').value], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'transcript.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

speed.addEventListener('input', () => {
  get('speed-value').textContent = `${Number(speed.value).toFixed(2)}×`;
});

function updateReferenceChoice() {
  const uploaded = referenceAudio.files.length > 0;
  voices.disabled = uploaded || !voices.value;
  get('clear-reference').hidden = !uploaded;
}

referenceAudio.addEventListener('change', updateReferenceChoice);
get('clear-reference').addEventListener('click', () => {
  referenceAudio.value = '';
  updateReferenceChoice();
  if (!voices.disabled) voices.focus();
  else referenceAudio.focus();
});

submit('tts', 'tts-status', '正在合成，首次请求需加载模型…', async () => {
  get('player').pause();
  get('synthesis').hidden = true;
  const reference = referenceAudio.files[0];
  if (!reference && !voices.value) throw new Error('请选择模板音色或上传参考音频。');
  const body = new FormData();
  body.set('text', get('script').value);
  body.set('language', get('tts-language').value);
  body.set('formate', get('tts-formate').value);
  body.set('speed', speed.value);
  if (reference) body.set('reference_audio', reference);
  else body.set('voice', voices.value);
  const response = await request('speech', { method: 'POST', body });
  if (audioUrl) URL.revokeObjectURL(audioUrl);
  audioUrl = URL.createObjectURL(await response.blob());
  get('player').src = audioUrl;
  get('download-wav').href = audioUrl;
  get('synthesis').hidden = false;
  status('tts-status', '语音已生成');
});
