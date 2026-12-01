'use strict';
(function (root, factory) {
  const Clock = factory();
  if (typeof module === 'object' && module.exports) module.exports = Clock;
  else root.KookPlaybackClock = Clock;
})(typeof window === 'object' ? window : globalThis, function () {
  const seconds = value => Number.isFinite(Number(value)) ? Math.max(0, Number(value)) : 0;
  return class PlaybackClock {
    constructor(now = () => performance.now()) {
      this.now = now;
      this.clear();
    }

    clear() {
      this.key = '';
      this.duration = this.position = this.samplePosition = this.correction = 0;
      this.at = this.now();
      this.correctionMs = 1500;
      this.running = false;
    }

    value(at = this.now()) {
      const elapsed = Math.max(0, at - this.at);
      const correction = this.correction * Math.max(0, 1 - elapsed / this.correctionMs);
      return Math.min(this.duration, Math.max(0, this.position +
        (this.running ? elapsed / 1000 : 0) + correction));
    }

    sync({key, position, duration, running}, at = this.now()) {
      if (!key || !seconds(duration)) { this.clear(); return; }
      const limit = seconds(duration), sample = Math.min(limit, seconds(position));
      const current = this.value(at), drift = sample - current;
      const discontinuity = key !== this.key || !!running !== this.running ||
        sample + 0.75 < this.samplePosition || Math.abs(drift) > 3;
      this.key = key;
      this.duration = limit;
      this.position = sample;
      this.samplePosition = sample;
      this.at = at;
      this.running = !!running;
      // Keep successive snapshots continuous; small corrections cannot reverse
      // the playhead. Track/seek/pause changes remain authoritative immediately.
      this.correction = !discontinuity && this.running ? current - sample : 0;
      this.correctionMs = Math.max(1500, Math.abs(this.correction) * 2000);
    }

    freeze() {
      this.position = this.value();
      this.at = this.now();
      this.correction = 0;
      this.running = false;
    }

    seek(position) {
      this.position = Math.min(this.duration, seconds(position));
      this.samplePosition = this.position;
      this.at = this.now();
      this.correction = 0;
    }
  };
});
