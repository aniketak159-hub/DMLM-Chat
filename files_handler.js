function handleFiles(files) {
  if (files.length === 0 || !activeId) {
    toast('Please select an active chat first', true);
    return;
  }
  const formData = new FormData();
  for (let file of files) {
    formData.append('files', file);
  }
  formData.append('sessionId', activeId);

  toast('Uploading ' + files.length + ' file(s)...');

  fetch('/upload', {
    method: 'POST',
    body: formData
  })
  .then(res => res.json())
  .then(data => {
    if (data.ok) {
      toast('✅ Uploaded: ' + data.files.join(', '));
      const now = Date.now();
      data.files.forEach(f => {
        messages.push({ role: 'user', content: '📎 Attached file: ' + f, ts: now });
      });
      if (typeof renderMessages === 'function') {
        renderMessages();
      }
      if (typeof updateActiveSession === 'function') {
        updateActiveSession();
      }
    } else {
      throw new Error(data.error?.message || 'Upload failed');
    }
  })
  .catch(e => {
    toast('❌ Upload failed: ' + e.message, true);
  });
}