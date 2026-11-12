// Safari reports keyCode 229 when Enter confirms an IME candidate.
export function sendsOnEnter(event) {
  return event.key === 'Enter' && !event.shiftKey && !event.repeat &&
    !event.nativeEvent?.isComposing && event.nativeEvent?.keyCode !== 229;
}
