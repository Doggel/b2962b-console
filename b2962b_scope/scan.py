"""Run one finite instrument-triggered acquisition on the scope worker."""
from queue import Empty

from b2962b_live import LiveCapture
from b2962b_output_control import (acquisition_totals, buffer_counts, disable_outputs,
                                   export_completed, initiate_scan, scan_active, stop_scanning)


def acquire(worker, dev, identity, folder, channels, metrics, save, auto_close, auto_export):
    emit = worker.events.put

    def publish(ch, offsets, samples):
        emit(('batch', (offsets, totals, samples)))

    try:
        totals = acquisition_totals(dev, channels)
        capture = LiveCapture(totals, folder if save else None, metrics, publish)
        if worker.closing.is_set():
            return
        initiate_scan(dev, channels, capture=capture)
    except (ValueError, RuntimeError, OSError) as error:
        # The worker rechecks idle state and outputs before enabling controls.
        emit(('rejected', str(error)))
        return

    emit(('started', (channels, metrics, capture.path)))
    problems = []
    cancelled = closed = idle = False
    try:
        while True:
            try:
                cmd, _ = worker.commands.get(timeout=.15)
            except Empty:
                cmd = None
            if cmd == 'trigger' and hasattr(dev, 'send_trigger'):
                dev.send_trigger()
            if cmd in ('stop', 'both', 'quit') or worker.closing.is_set():
                cancelled = True
                state, errors = stop_scanning(dev, identity, close_outputs=cmd == 'both')
                problems.extend(errors)
                closed = cmd == 'both' and not any(state.outputs.values()) and not errors
                idle = not state.running
                if not idle:
                    raise RuntimeError('。'.join(problems))
            else:
                idle = not scan_active(dev)
            if idle and not cancelled and auto_close:
                _, errors = disable_outputs(dev)
                problems.extend(errors)
                closed = not errors
            capture.read(dev, drain=idle, completed=idle and not cancelled)
            if idle:
                break
            if capture.error:
                raise RuntimeError(capture.error)
    except Exception as error:
        problems.append(str(error))
        if not idle:
            try:
                _, errors = stop_scanning(dev, identity, close_outputs=auto_close)
                problems.extend(errors)
                closed = auto_close and not errors
            except Exception as stop_error:
                problems.append(f'中止未确认：{stop_error}')
    finally:
        if not capture.finished:
            capture.finish(dev)
    if capture.error and capture.error not in problems:
        problems.append(capture.error)

    message = '扫描已终止' if cancelled else ('扫描已结束' if problems else '扫描完成')
    if closed:
        message += '，两路输出均已关闭'
    elif not problems:
        message += '，请核对下方输出状态'
    if auto_export and not cancelled and idle:
        try:
            if buffer_counts(dev, channels) != totals:
                raise RuntimeError('仪器缓冲区点数与预计不符')
            previous_timeout = getattr(dev, 'timeout', 3000)
            try:
                dev.timeout = 15000
                path = export_completed(dev, channels, folder)
            finally:
                dev.timeout = previous_timeout
            if not path:
                raise RuntimeError('没有有效测量数据')
            emit(('exported', path))
            message += '，已导出常规 IV 文件'
        except Exception as error:
            problems.append(f'自动导出失败：{error}')
    emit(('stopped', message + '。'))
    if problems:
        emit(('warning', message + '。' + '。'.join(problems)))
