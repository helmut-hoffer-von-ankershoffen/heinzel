// The private API's messages can include paths, names and arguments. Only report fixed categories.
export async function sessionFailure(response) {
  let text;
  try {
    text = await response.text();
  } catch {
    return "unavailable"; // navigation may have destroyed the response
  }
  if (text.trim() === "Invalid HTTP request received.") return "HTTP protocol";
  let error;
  try {
    error = JSON.parse(text)?.error;
  } catch {
    return "non-JSON";
  }
  if (typeof error !== "string") return "other JSON";
  if (error.startsWith("The session root")) return "session root";
  if (error.startsWith("The session index")) return "session index";
  if (error.startsWith("Session files must")) return "session file";
  if (error.startsWith("This operation requires an authenticated")) return "identity";
  if (error.startsWith("Invalid arguments for")) return "arguments";
  return "other refusal";
}
