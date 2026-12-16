/** `/chat` is a new conversation; `/chat/{id}` is an existing one. */
export function conversationIdFromChatPath(pathname: string): string | null {
  const match = /^\/chat\/([^/]+)\/?$/.exec(pathname);
  return match ? decodeURIComponent(match[1]) : null;
}
