const {test} = require('node:test');
const assert = require('node:assert/strict');
const PlaybackClock = require('../ui/playback-clock.js');

function fixture(position = 10, duration = 180) {
  let now = 0;
  const clock = new PlaybackClock(() => now);
  clock.sync({key: 'channel-a/song-a', position, duration, running: true});
  return {clock, advance: ms => { now += ms; },
    sync: changes => clock.sync({key: clock.key, duration, position: clock.value(), running: true, ...changes})};
}

test('moves every frame at real-time speed between five-second snapshots', () => {
  const {clock, advance} = fixture();
  for (let frame = 1; frame <= 300; frame++) {
    advance(1000 / 60);
    assert.ok(Math.abs(clock.value() - (10 + frame / 60)) < 1e-9);
  }
});

test('small server drift corrects continuously without reversing the playhead', () => {
  const {clock, advance, sync} = fixture();
  advance(5000);
  sync({position: 14.4});
  assert.equal(clock.value(), 15);
  let previous = clock.value();
  for (let frame = 0; frame < 120; frame++) {
    advance(1000 / 60);
    const current = clock.value();
    assert.ok(current >= previous);
    assert.ok(current - previous <= 1 / 60 + 1e-9);
    previous = current;
  }
  assert.ok(Math.abs(clock.value() - 16.4) < 1e-9);
});

test('pause freezes, resume continues, and large external seeks reset immediately', () => {
  const {clock, advance, sync} = fixture();
  advance(2000);
  sync({position: 12, running: false});
  advance(5000);
  assert.equal(clock.value(), 12);
  sync({position: 12, running: true});
  advance(1000);
  assert.equal(clock.value(), 13);
  sync({position: 80});
  assert.equal(clock.value(), 80);
});

test('seeking, looping the same song, and changing channel cannot retain old time', () => {
  const {clock, advance, sync} = fixture(100);
  clock.seek(140.25);
  assert.equal(clock.value(), 140.25);
  advance(1000);
  assert.equal(clock.value(), 141.25);
  sync({position: 0});
  assert.equal(clock.value(), 0);
  sync({key: 'channel-b/song-a', position: 25});
  assert.equal(clock.value(), 25);
});

test('disconnection freezes and background time never exceeds song duration', () => {
  const {clock, advance, sync} = fixture(178);
  advance(1000);
  clock.freeze();
  advance(120000);
  assert.equal(clock.value(), 179);
  sync({position: 179});
  advance(120000);
  assert.equal(clock.value(), 180);
  sync({key: '', duration: 0, position: 0});
  assert.equal(clock.value(), 0);
  assert.equal(clock.running, false);
});
