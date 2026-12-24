// Whether she is still speaking, held through the short gaps between mouth chunks.
//
// Mouth values arrive a chunk at a time, about as fast as they are played, so the queue runs dry
// for a moment between chunks. Speech counts as over only once it has been dry for `gapSeconds`:
// a shorter gap flipped her to idle and back, restarting the body's crossfade each time.
export const SPEECH_GAP_SECONDS = 0.6;

export function createSpeechHold(gapSeconds = SPEECH_GAP_SECONDS) {
  let spokeAt = -Infinity;
  return {
    // `now` in seconds on any steady clock; `mouthMoving` whether a value is queued this frame.
    isSpeaking(now, mouthMoving) {
      if (mouthMoving) spokeAt = now;
      return now - spokeAt < gapSeconds;
    },
    // The mouth was stopped on purpose (a new turn): speech is over now, not after the gap.
    end() { spokeAt = -Infinity; },
  };
}
