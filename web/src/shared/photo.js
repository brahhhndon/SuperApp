/**
 * A phone photo (often 4–8 MB, sometimes HEIC) as a JPEG of at most `longest`
 * pixels on its long side, a few hundred kB that a model reads as well.
 *
 * Decoded by the browser itself: Safari on the iPhone reads HEIC, so a photo
 * leaves the phone as a JPEG. Claude reads JPEG, PNG, WebP and GIF but not HEIC,
 * and the server has no HEIC decoder, so this is where the conversion happens.
 * A browser that cannot decode the file sends it as it is, and the server says
 * why it was refused. Shared by the Trip menu reader and Add's photo capture.
 */
export async function asJpeg(file, longest = 1800, name = 'photo.jpg') {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, longest / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => { canvas.toBlob(resolve, 'image/jpeg', 0.85); });
    return blob ? new File([blob], name, { type: 'image/jpeg' }) : file;
  } catch {
    return file;     // a browser that cannot decode it here: send it as it is
  }
}
