export function fullNameError(name) {
  const length = Array.from(name.trim()).length;
  if (length < 1) return "Enter your full name.";
  if (length > 100) return "Use 100 characters or fewer.";
  if (name.includes("\0")) return "Enter a valid full name.";
  return "";
}

export function newPasswordError(password) {
  if (Array.from(password).length < 8) return "Use at least 8 characters.";
  if (new TextEncoder().encode(password).length > 72) return "Use a password of at most 72 UTF-8 bytes.";
  if (password.includes("\0")) return "Passwords cannot contain null characters.";
  return "";
}
