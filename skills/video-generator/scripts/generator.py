import os
import time
from volcenginesdkarkruntime import Ark   # Install SDK:  pip install 'volcengine-python-sdk[ark]'
from dotenv import load_dotenv
import requests
import argparse
from PIL import Image
import base64
from io import BytesIO


load_dotenv()


def image_to_base64(image_path, fmt='jpeg') -> str:
    image = Image.open(image_path).convert('RGB')
    output_buffer = BytesIO()
    image.save(output_buffer, format=fmt)
    byte_data = output_buffer.getvalue()
    b64_str = base64.b64encode(byte_data).decode('utf-8')
    return f'data:image/{fmt};base64,' + b64_str


def audio_to_base64(audio_path):
    with open(audio_path, "rb") as f:
        base64_str = base64.b64encode(f.read()).decode("utf-8")
    ext = audio_path.split(".")[-1]
    return f"data:audio/{ext};base64,{base64_str}"


def _encode_image_item(x: str, role: str) -> dict:
    if isinstance(x, str) and x.startswith('http'):
        return {"type": "image_url", "image_url": {"url": x}, "role": role}
    if isinstance(x, str) and os.path.exists(x):
        return {"type": "image_url", "image_url": {"url": image_to_base64(x)}, "role": role}
    raise ValueError(f"input image must be either a url or local file path, invalid image path: {x}")


def save_to_local(url, output_path=None):
    if output_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        video_file = output_path
    else:
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
        output_dir = os.path.join(repo_root, "outputs", "video-generator")
        os.makedirs(output_dir, exist_ok=True)
        ms_ts = int(time.time() * 1000)
        video_file = os.path.join(output_dir, f"dance_{ms_ts}.mp4")

    resp = requests.get(url, timeout=180)
    resp.raise_for_status()
    with open(video_file, 'wb') as f:
        f.write(resp.content)

    return video_file


class VideoGenerator:
    def __init__(self, base_url, api_key, model_name):
        self.client = Ark(
            base_url=base_url,
            api_key=api_key,
        )
        self.model_name = model_name

    def generate(
        self,
        prompt,
        input_images=None,
        first_frame=None,
        last_frame=None,
        input_videos=None,
        input_audios=None,
        generate_audio=True,
        ratio="adaptive",
        duration=5,
        frames=-1,
        resolution="720p",
        watermark=False,
        output_path=None,
    ):
        """
        支持的类型：
        1. 纯文本（T2V）
        2. 首帧 / 首尾帧图生视频（first_frame / last_frame，I2V 强烈推荐）
        3. 文本 + 多参考图（reference_image）
        4. 文本 + 参考视频（reference_video，运镜/动作参考）
        5. 文本 + 参考音频（reference_audio，卡点/配乐参考）
        6. 以上多模态自由组合
        """
        last_error = ""
        content = [{"type": "text", "text": prompt}]

        # 首帧 / 尾帧优先加入，与 Prompt 中的「首帧为图片1」对齐
        if first_frame:
            content.append(_encode_image_item(first_frame, "first_frame"))
        if last_frame:
            content.append(_encode_image_item(last_frame, "last_frame"))

        if input_images:
            for x in input_images:
                if x:
                    content.append(_encode_image_item(x, "reference_image"))

        if input_videos:
            for x in input_videos:
                if isinstance(x, str) and x.startswith('http'):
                    content.append({"type": "video_url", "video_url": {"url": x}, "role": "reference_video"})
                else:
                    raise ValueError(f"input video must be a url, invalid video path: {x}")

        if input_audios:
            for x in input_audios:
                if isinstance(x, str) and x.startswith('http'):
                    content.append({"type": "audio_url", "audio_url": {"url": x}, "role": "reference_audio"})
                elif isinstance(x, str) and os.path.exists(x):
                    content.append({"type": "audio_url", "audio_url": {"url": audio_to_base64(x)}, "role": "reference_audio"})
                else:
                    raise ValueError(f"input audio must be either a url or local file path, invalid audio path: {x}")

        kwargs = {
            'model': self.model_name,
            'content': content,
            'generate_audio': generate_audio,
            'ratio': ratio,
            'resolution': resolution,
            'watermark': watermark,
        }
        if frames > 0:
            kwargs['frames'] = frames
        else:
            kwargs['duration'] = duration

        create_result = self.client.content_generation.tasks.create(**kwargs)
        task_id = create_result.id
        poll_intervals = (5, 6, 8, 10, 12)
        attempt = 0

        while True:
            get_result = self.client.content_generation.tasks.get(task_id=task_id)
            status = get_result.status
            if status == "succeeded":
                video_url = get_result.content.video_url
                video_file = save_to_local(video_url, output_path=output_path)
                print("----- task succeeded -----")
                print(f'Video url: {video_url}')
                print(f'Saved to: {video_file}')
                break
            elif status == "failed":
                print("----- task failed -----")
                print(f"Error: {get_result.error}")
                last_error = str(get_result.error)
                break
            else:
                wait_s = poll_intervals[min(attempt, len(poll_intervals) - 1)]
                attempt += 1
                print(f"Task status: {status}, Retrying after {wait_s} seconds...", flush=True)
                time.sleep(wait_s)
        return last_error


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="generate video from prompt (Seedance / Ark)")
    parser.add_argument("--prompt", type=str, required=True, help="prompt to generate video")
    parser.add_argument("--first-frame", type=str, default=None, help="first frame image URL/path (role=first_frame)")
    parser.add_argument("--last-frame", type=str, default=None, help="last frame image URL/path (role=last_frame)")
    parser.add_argument("--images", type=str, default=None, help="reference images, comma-separated")
    parser.add_argument("--videos", type=str, default=None, help="reference videos, comma-separated")
    parser.add_argument("--audios", type=str, default=None, help="reference audios, comma-separated")
    parser.add_argument("--ratio", type=str, default="adaptive", choices=["adaptive", "16:9", "9:16", "1:1", "3:4", "4:3", "21:9"], help="aspect ratio")
    parser.add_argument("--duration", type=int, default=5, help="duration of the video in seconds")
    parser.add_argument("--frames", type=int, default=-1, help="exact frame count (-1 uses duration)")
    parser.add_argument("--resolution", type=str, default="720p", choices=["720p", "1080p", "480p"], help="resolution")
    parser.add_argument("--watermark", action="store_true", help="add watermark")
    parser.add_argument("--no-audio", action="store_true", help="disable native Seedance audio generation")
    parser.add_argument("--output", type=str, default=None, help="exact local output mp4 path")

    args = parser.parse_args()
    generator = VideoGenerator(
        os.getenv("VIDEO_GEN_BASE_URL"),
        os.getenv("VIDEO_GEN_API_KEY"),
        os.getenv("VIDEO_GEN_MODEL"),
    )

    err = generator.generate(
        args.prompt,
        input_images=[x for x in args.images.split(',') if x.strip()] if args.images else None,
        first_frame=args.first_frame,
        last_frame=args.last_frame,
        input_videos=[x for x in args.videos.split(',') if x.strip()] if args.videos else None,
        input_audios=[x for x in args.audios.split(',') if x.strip()] if args.audios else None,
        generate_audio=not args.no_audio,
        ratio=args.ratio,
        duration=args.duration,
        frames=args.frames,
        resolution=args.resolution,
        watermark=args.watermark,
        output_path=args.output,
    )
    if err:
        print(f"GENERATION_FAILED: {err}")
        import sys as _sys
        _sys.exit(2)
