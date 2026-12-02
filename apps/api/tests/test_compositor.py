import shutil
import subprocess

import pytest
from PIL import Image

import compositor
from compositor import effective_frame, evaluate_pose, invert, local_matrix, mul


def test_pose_interpolation_and_hold():
    keys = [{"frame": 1, "position": [0, 0, 0]}, {"frame": 11, "position": [10, 0, 0], "rotation_degrees": [0, 0, 90]}]
    assert evaluate_pose(keys, 1)[0] == 0
    assert evaluate_pose(keys, 6)[0] == pytest.approx(5)
    assert evaluate_pose(keys, 6)[3] == pytest.approx(45)
    assert evaluate_pose(keys, 99)[0] == 10  # held after the last keyframe


def test_animate_on_holds_poses():
    assert [effective_frame(f, 3) for f in range(1, 8)] == [1, 1, 1, 4, 4, 4, 7]


def test_matrix_inverse_roundtrip():
    m = mul(local_matrix(3, -2, 30, 1.5, 0.5), local_matrix(1, 1, 0, 1, 1))
    ident = mul(m, invert(m))
    assert ident == pytest.approx((1, 0, 0, 0, 1, 0), abs=1e-9)


def test_pivot_is_where_the_layer_rotates(tmp_path):
    # 100x100 red square, pivot at its top-left (0,1), rotated 90deg: it must swing about that corner.
    Image.new("RGBA", (100, 100), (255, 0, 0, 255)).save(tmp_path / "sq.png")
    manifest = {"width": 320, "height": 180, "fps": 12, "duration_frames": 1, "layers": [{
        "name": "sq", "staged_file": "sq.png", "height_units": 4, "pivot": [0, 1],
        "keyframes": [{"frame": 1, "position": [0, 0, 0], "rotation_degrees": [0, 0, 90]}]}]}
    frame = list(compositor.iter_frames(manifest, tmp_path))[0][1]
    # centre of frame is the pivot; after +90deg CCW the square (hanging right/down) sits right/up of it
    assert frame.getpixel((160 + 20, 90 - 20)) == (255, 0, 0)
    assert frame.getpixel((160 - 20, 90 + 20)) == (0, 0, 0)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_render_video_is_valid_mp4(tmp_path):
    Image.new("RGBA", (64, 64), (0, 255, 0, 255)).save(tmp_path / "a.png")
    manifest = {"width": 160, "height": 90, "fps": 12, "duration_frames": 6, "animate_on": 2, "layers": [{
        "name": "a", "staged_file": "a.png", "height_units": 4,
        "keyframes": [{"frame": 1, "position": [-3, 0, 0]}, {"frame": 6, "position": [3, 0, 0]}]}]}
    out = tmp_path / "o.mp4"
    compositor.render_video(manifest, tmp_path, out)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height",
                            "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert "h264,160,90" in probe
