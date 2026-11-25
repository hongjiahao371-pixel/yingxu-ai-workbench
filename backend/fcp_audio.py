"""FCP7 channel routing, matched against Premiere 25.3's stereo XML export."""
import copy
import math
import xml.etree.ElementTree as ET


def stereo_export(root):
    """FCP7 represents a stereo clip as two linked, explicitly routed tracks."""
    audio = root.find('.//sequence/media/audio')
    tracks = audio.findall('track') if audio is not None else []
    if audio is None:
        raise ValueError('XML export has no audio section')
    for original in tracks:
        audio.remove(original)
    ET.SubElement(audio, 'numOutputChannels').text = '2'
    outputs = ET.SubElement(audio, 'outputs')
    for channel in (1, 2):
        group = ET.SubElement(outputs, 'group')
        for key, value in [('index', channel), ('numchannels', 1), ('downmix', 0)]:
            ET.SubElement(group, key).text = str(value)
        ET.SubElement(ET.SubElement(group, 'channel'), 'index').text = str(channel)
    for ti, original in enumerate(tracks):
        for channel in (1, 2):
            track = copy.deepcopy(original)
            track.set('premiereTrackType', 'Stereo')
            track.set('currentExplodedTrackIndex', str(channel - 1))
            track.set('totalExplodedTrackCount', '2')
            for ci, clip in enumerate(track.findall('clipitem'), 1):
                file_id = clip.find('file').get('id')
                clip_ids = [clip.get('id'), clip.get('id') + '-right']
                clip.set('id', clip_ids[channel - 1])
                clip.set('premiereChannelType', 'stereo')
                if channel == 2:
                    clip.remove(clip.find('file'))
                    ET.SubElement(clip, 'file', id=file_id)
                for node in clip.findall('sourcetrack') + clip.findall('link'):
                    clip.remove(node)
                source = ET.SubElement(clip, 'sourcetrack')
                ET.SubElement(source, 'mediatype').text = 'audio'
                ET.SubElement(source, 'trackindex').text = str(channel)
                for index, clip_id in enumerate(clip_ids, 1):
                    link = ET.SubElement(clip, 'link')
                    for key, value in [('linkclipref', clip_id), ('mediatype', 'audio'),
                                       ('trackindex', ti * 2 + index), ('clipindex', ci), ('groupindex', 1)]:
                        ET.SubElement(link, key).text = str(value)
            ET.SubElement(track, 'outputchannelindex').text = str(channel)
            audio.append(track)


def fixed_level(effect):
    """Only the plain constant linear amplitude control is supported."""
    if effect.findtext('effectid') != 'audiolevels' or effect.findall('.//keyframe'):
        return None
    params = effect.findall('parameter')
    if len(params) != 1 or params[0].findtext('parameterid') != 'level':
        return None
    try:
        gain = float(params[0].findtext('value'))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(gain) or not 0 <= gain <= 100:
        return None
    return 1.0 if effect.findtext('pproBypass', 'false').lower() == 'true' else gain


def read_audio(root, sequence, fps, issue):
    files = {f.get('id'): f for f in root.iter('file') if f.find('pathurl') is not None}
    rows = []
    audio = sequence.find('./media/audio')
    if audio is None:
        return rows
    groups = audio.findall('./outputs/group')
    if audio.findtext('numOutputChannels', '2') != '2' or (groups and [
        (g.findtext('index'), g.findtext('numchannels'), g.findtext('downmix'),
         [c.text for c in g.findall('./channel/index')]) for g in groups
    ] != [('1', '1', '0', ['1']), ('2', '1', '0', ['2'])]):
        issue('channels', 'XML 包含非标准立体声总线或下混，请先导出立体声混音')
    for ti, track in enumerate(sequence.findall('./media/audio/track')):
        try:
            if float(track.get('PannerCurrentValue', '.5')) != .5:
                raise ValueError()
            # Premiere writes one sentinel start key even without automation.
            # Other panning/keyframe layouts must never silently become centered.
            allowed = {'PannerCurrentValue', 'PannerStartKeyframe', 'PannerName'}
            if any(k.startswith('Panner') and k not in allowed for k in track.attrib):
                raise ValueError()
            if track.get('PannerName', 'Balance') != 'Balance':
                raise ValueError()
            if 'PannerStartKeyframe' in track.attrib:
                key = [float(x) for x in track.get('PannerStartKeyframe').split(',')]
                if len(key) != 8 or key[0] >= 0 or key[1:] != [.5, 0, 0, 0, 0, 0, 0]:
                    raise ValueError()
        except (TypeError, ValueError):
            issue('channels', 'XML 包含声像调整或自动化，请先导出立体声混音')
        for clip in track.findall('clipitem'):
            file = clip.find('file')
            if file is not None:
                file = files.get(file.get('id'), file)
            if file is None or file.find('pathurl') is None:
                issue('reference', '音频缺少本地媒体引用');continue
            rate = clip.find('rate')
            hz = float(rate.findtext('timebase', str(fps))) if rate is not None else fps
            if rate is not None and rate.findtext('ntsc', 'FALSE').upper() == 'TRUE':hz *= 1000/1001
            start = float(clip.findtext('start', '0')) / fps
            duration = (float(clip.findtext('end', '0')) / fps) - start
            source_in = float(clip.findtext('in', '0')) / hz
            source_duration = (float(clip.findtext('out', '0')) / hz) - source_in
            if abs(source_duration - duration) > 1 / max(hz, fps) + 1e-6:
                issue('speed', '音频源时长与时间线不一致，需先渲染变速')
            row = dict(track=ti, track_name=track.findtext('name', f'原音轨 {ti+1}'), name=clip.findtext('name', '音频'), path=file.findtext('pathurl'),
                       start=start, duration=duration, source_in=source_in, gain=1, image=False)
            source = clip.find('sourcetrack')
            if source is not None:
                # Stereo pair exports select one source channel and one bus channel.
                # Do not guess arbitrary mono panning, surround, or track assignments.
                try:
                    src = int(source.findtext('trackindex', '0'))
                    dst = int(track.findtext('outputchannelindex', '0'))
                    valid = (source.findtext('mediatype') == 'audio' and src in (1, 2) and dst in (1, 2)
                             and clip.get('premiereChannelType') == 'stereo'
                             and track.get('premiereTrackType') == 'Stereo'
                             and track.get('totalExplodedTrackCount') == '2')
                    pan = float(track.get('PannerCurrentValue', '.5'))
                    if not valid or pan != .5:raise ValueError()
                    row.update(source_channel=src - 1, output_channel=dst - 1)
                    pair=sorted({link.findtext('linkclipref') for link in clip.findall('link') if link.findtext('mediatype')=='audio' and link.findtext('linkclipref')})
                    if len(pair)==2 and clip.get('id') in pair:row['stereo_pair']=pair
                except (TypeError, ValueError):
                    issue('channels', 'XML 音频声道或声像不是已支持的立体声路由，请先导出立体声混音')
            elif track.find('outputchannelindex') is not None:
                issue('channels', 'XML 指定了输出声道但没有明确的源声道')
            for effect in clip.findall('./filter/effect'):
                gain = fixed_level(effect)
                if gain is None:issue('effects', '音频包含未转换的效果或音量关键帧', False)
                else:row['gain'] *= gain
            rows.append(row)
    return rows
