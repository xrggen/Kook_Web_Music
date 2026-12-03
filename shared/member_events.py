"""Bounded in-memory change notifications; never query members or block the gateway."""
from __future__ import annotations

import queue
import threading
import uuid


class Subscription:
    def __init__(self, bus, topic):
        self.bus, self.topic = bus, topic
        self.queue = queue.Queue(maxsize=1)
        self.closed = False

    def get(self, timeout=15):
        return self.queue.get(timeout=timeout)

    def close(self):
        with self.bus.lock:
            self.closed = True
            self.bus.subscribers.discard(self)
            self.bus._offer(self, None)


class NoticeBus:
    def __init__(self, capacity=64):
        self.lock = threading.RLock()
        self.subscribers = set()
        self.capacity = capacity
        self.epoch = uuid.uuid4().hex
        self.revision = 0

    @staticmethod
    def _offer(subscription, notice):
        try: subscription.queue.put_nowait(notice)
        except queue.Full:
            try:
                previous = subscription.queue.get_nowait()
                if notice and previous and (previous.get('type') == 'resync' or previous.get('channel_id') != notice.get('channel_id')):
                    notice = {**notice,'type':'resync','channel_id':None}
            except queue.Empty: pass
            try: subscription.queue.put_nowait(notice)
            except queue.Full: pass

    def subscribe(self, topic=None):
        with self.lock:
            if len(self.subscribers) >= self.capacity:
                raise ValueError('member subscription capacity reached')
            subscription = Subscription(self, topic)
            self.subscribers.add(subscription)
            self._offer(subscription, {'type':'ready', 'source_epoch':self.epoch, 'revision':self.revision})
            return subscription

    def publish(self, topic=None, **payload):
        with self.lock:
            self.revision += 1
            notice = {**payload, 'type':'changed' if topic is not None else 'resync',
                      'source_epoch':self.epoch, 'revision':self.revision}
            for subscription in tuple(self.subscribers):
                if topic is None or subscription.topic is None or subscription.topic == topic:
                    self._offer(subscription, notice)


SERVICE_MEMBERS = NoticeBus()
