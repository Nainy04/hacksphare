/** Photo checks + compression in the browser, and uploads with progress. */
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_PHOTO_MB = 25

async function looksLikeImage(file: Blob) {
  const b = new Uint8Array(await file.slice(0, 12).arrayBuffer())
  const jpeg = b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff
  const png = b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47
  const webp = String.fromCharCode(...b.slice(0, 4)) === 'RIFF' && String.fromCharCode(...b.slice(8, 12)) === 'WEBP'
  return jpeg || png || webp
}

/** Validate, apply camera rotation, resize to <= 1600 px and re-encode as JPEG (~200–500 KB). */
export async function preparePhoto(file: File): Promise<{ blob: Blob; previewUrl: string }> {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (/^(heic|heif)$/.test(ext) || /heic|heif/.test(file.type)) throw new Error('iPhone HEIC photos are not supported. Choose “Most Compatible” in Camera settings, or take a screenshot of the photo.')
  if (!IMAGE_TYPES.includes(file.type) && !['jpg', 'jpeg', 'png', 'webp'].includes(ext)) throw new Error('Please choose a JPG, PNG or WEBP photo.')
  if (file.size > MAX_PHOTO_MB * 1024 * 1024) throw new Error(`This photo is larger than ${MAX_PHOTO_MB} MB. Please choose a smaller one.`)
  if (!(await looksLikeImage(file))) throw new Error("This file isn't really a JPG, PNG or WEBP image.")
  let bmp: ImageBitmap
  try {
    bmp = await createImageBitmap(file, { imageOrientation: 'from-image' } as ImageBitmapOptions)
  } catch {
    throw new Error("This photo couldn't be opened. It may be damaged. Try another one.")
  }
  const scale = Math.min(1, 1600 / Math.max(bmp.width, bmp.height))
  const w = Math.round(bmp.width * scale), h = Math.round(bmp.height * scale)
  const canvas = document.createElement('canvas')
  canvas.width = w; canvas.height = h
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, w, h)
  ctx.drawImage(bmp, 0, 0, w, h)
  bmp.close?.()
  const blob = await new Promise<Blob | null>(r => canvas.toBlob(r, 'image/jpeg', 0.85))
  if (!blob) throw new Error("This photo couldn't be processed. Try another one.")
  return { blob, previewUrl: URL.createObjectURL(blob) }
}

export type UploadHandle<T> = { promise: Promise<T>; abort: () => void }

/** multipart POST with upload progress (fetch can't report it). Errors carry the server's message. */
export function uploadWithProgress<T>(url: string, form: FormData, onProgress: (pct: number) => void): UploadHandle<T> {
  const xhr = new XMLHttpRequest()
  const promise = new Promise<T>((resolve, reject) => {
    xhr.open('POST', url)
    xhr.upload.onprogress = e => { if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100)) }
    xhr.onload = () => {
      let body: any = null
      try { body = JSON.parse(xhr.responseText) } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(body as T)
      if (xhr.status === 413) return reject(new Error('The file is too large for the server. Please send a smaller photo or a shorter voice note.'))
      if (xhr.status === 504) return reject(new Error('The server took too long to respond. Please try again.'))
      reject(new Error(body?.detail ? String(body.detail) : `Upload failed (${xhr.status}). Please try again.`))
    }
    xhr.onerror = () => reject(new Error("Couldn't reach the server. Check your internet connection and try again."))
    xhr.onabort = () => reject(new DOMException('cancelled', 'AbortError'))
    xhr.send(form)
  })
  return { promise, abort: () => xhr.abort() }
}
