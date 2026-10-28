from voicedock.speech_packets import PacketSchedule


def test_startup_does_not_starve_the_first_eighty_milliseconds():
    schedule = PacketSchedule()
    schedule.sent(1920, 0, 20)
    now, pending, endpoint = 0.0, 0, .08
    gaps, sizes = [], []
    for _ in range(90):
        now += .05
        pending += 1
        schedule.computed(50)
        if schedule.ready(pending, now):
            now += .02 + .005 * (pending-1)
            gaps.append(max(0, now-endpoint))
            endpoint = max(endpoint, now) + pending * .08
            sizes.append(pending)
            schedule.sent(pending * 1920, now, 20+5*(pending-1))
            pending = 0
    assert max(gaps) < .001
    assert sizes[:2] == [1, 1]
    assert 2 in sizes and 3 in sizes


def test_overloaded_cycle_amortizes_decoder_work_instead_of_repeating_single_frames():
    schedule = PacketSchedule()
    schedule.sent(1920, 0, 20)
    schedule.computed(100)
    assert not schedule.ready(1, .10)
    assert schedule.ready(2, .10)
    assert schedule.ready(3, .01)


def test_batched_recovery_catches_up_without_losing_any_frames():
    schedule = PacketSchedule()
    schedule.sent(1920, 0, 25)
    now, pending, sent = 0.0, 0, 1
    for _ in range(90):
        now += .062
        pending += 1
        schedule.computed(62)
        if schedule.ready(pending, now):
            cost = 25 + 5 * (pending - 1)
            now += cost / 1000
            sent += pending
            schedule.sent(pending * 1920, now, cost)
            pending = 0
    assert sent + pending == 91
    assert now < sent * .08, 'Decoder batching must recover sustained real time'


def test_sustained_busy_desktop_uses_three_when_two_cannot_replenish_audio():
    schedule = PacketSchedule()
    schedule.sent(1920, 0, 25)
    schedule.frame_ms, schedule.decode_ms = 70, 25
    # Two frames cost 165ms for 160ms of sound; three cost 235ms for 240ms.
    assert not schedule.ready(1, .07)
    assert not schedule.ready(2, .14)
    assert schedule.ready(3, .21)


def test_fixed_packet_probe_waits_for_its_priming_and_subsequent_frames():
    schedule = PacketSchedule(minimum_frames=3)
    assert not schedule.ready(1, .05)
    assert not schedule.ready(2, .1)
    assert schedule.ready(3, .15)
    schedule.sent(5760, .18, 30)
    assert not schedule.ready(2, .3)
    assert schedule.ready(3, .35)
