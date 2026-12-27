import { useEffect, useRef, useState } from 'react'
import api from './api'

const MAX_FILES = 5
const MAX_FILES_BYTES = 50 * 1024 * 1024

// Sent with error reports, to reproduce them.
const deviceDetails = () => {
  const webApp = window.Telegram?.WebApp
  return [
    navigator.userAgent,
    `${window.innerWidth}x${window.innerHeight}`,
    webApp?.initData && `Telegram ${webApp.platform} ${webApp.version}`,
  ].filter(Boolean).join(', ').slice(0, 1000)
}

function SupportForm({ kind, page, onClose, t }) {
  const [body, setBody] = useState('')
  const [files, setFiles] = useState([])
  const [sending, setSending] = useState(false)
  const openRef = useRef(false)
  useEffect(() => {
    openRef.current = true
    return () => { openRef.current = false }
  }, [])
  const overLimit = files.length > MAX_FILES
    || files.reduce((total, file) => total + file.size, 0) > MAX_FILES_BYTES

  const addFiles = (event) => {
    const added = Array.from(event.target.files)
    setFiles((current) => [...current, ...added])
    // Lets the same file be chosen again after it was removed.
    event.target.value = ''
  }

  const submit = async (event) => {
    event.preventDefault()
    const form = new FormData()
    form.append('kind', kind)
    form.append('body', body.trim())
    files.forEach((file) => form.append('files', file))
    if (kind === 'error') {
      form.append('page', page)
      form.append('device', deviceDetails())
    }
    setSending(true)
    try {
      await api.post('/api/support', form)
      alert(t.supportSent)
      // If this window was closed while sending, another may be open by now.
      if (openRef.current) onClose()
    } catch (error) {
      console.error('Failed to write to support:', error)
      alert(error.response?.status === 413 ? t.attachLimit : t.failedToSendMessage)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="details-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="message-composer" role="dialog" aria-modal="true" aria-labelledby="support-title">
        <div className="details-header">
          <h2 id="support-title">{kind === 'error' ? t.reportError : t.help}</h2>
          <button type="button" onClick={onClose} aria-label={t.close}>×</button>
        </div>
        <form onSubmit={submit}>
          <textarea autoFocus value={body} maxLength={2000} onChange={(event) => setBody(event.target.value)} placeholder={t.writeYourMessage} />
          {files.length > 0 && (
            <div className="city-selections">
              {files.map((file, index) => (
                <div className="city-selection" key={`${index}-${file.name}`}>
                  <span className="attachment-name">{file.name}</span>
                  <button type="button" onClick={() => setFiles(files.filter((_, position) => position !== index))} aria-label={`${t.remove} ${file.name}`}>−</button>
                </div>
              ))}
            </div>
          )}
          <label className="attach-button">
            {t.attachFiles}
            <input type="file" accept="image/*,video/*" multiple onChange={addFiles} />
          </label>
          <p className={`request-message ${overLimit ? 'request-error' : ''}`}>{t.attachLimit}</p>
          <button type="submit" className="submit-button" disabled={sending || overLimit || !body.trim()}>{sending ? t.sending : t.send}</button>
        </form>
      </section>
    </div>
  )
}

export default function Support({ page, t }) {
  const [kind, setKind] = useState(null)
  return (
    <>
      <footer className="support-buttons">
        <button type="button" onClick={() => setKind('help')}>{t.help}</button>
        <button type="button" onClick={() => setKind('error')}>{t.reportError}</button>
      </footer>
      {kind && <SupportForm kind={kind} page={page} onClose={() => setKind(null)} t={t} />}
    </>
  )
}
