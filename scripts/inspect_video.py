
import cv2

video = cv2.VideoCapture("traffic.mp4")

if not video.isOpened():
    print("Error: Cannot open video")
    exit()

# Extract video properties
width = int(video.get(cv2.CAP_PROP_FRAME_WIDTH))
height = int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
fps = video.get(cv2.CAP_PROP_FPS)
total_frames = int(video.get(cv2.CAP_PROP_FRAME_COUNT))

# Calculate video duration
duration = total_frames / fps if fps > 0 else 0

print("VIDEO INFORMATION")
print("-----------------")
print("Width:", width)
print("Height:", height)
print("FPS:", fps)
print("Total Frames:", total_frames)
print("Duration:", round(duration, 2), "seconds")

video.release()
