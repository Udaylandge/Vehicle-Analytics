# DeepStream 7.1 Triton multiarch image with Python bindings (pyds)
FROM nvcr.io/nvidia/deepstream:7.1-triton-multiarch

ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    python3-pip \
    python3-gi \
    python3-gst-1.0 \
    gstreamer1.0-rtsp \
    libgstrtspserver-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Install DeepStream Python bindings (pyds) for Python 3.10 inside DS 7.1
RUN /opt/nvidia/deepstream/deepstream/user_deepstream_python_apps_install.sh --version 1.2.0 || true

WORKDIR /app
RUN pip3 install --no-cache-dir python-dotenv==1.2.4 requests==2.34.2

COPY config/ /app/deepstream/config/
COPY deepstream_app.py event_pipeline.py download_models.sh /app/deepstream/
RUN chmod +x /app/deepstream/download_models.sh

WORKDIR /app/deepstream
CMD ["bash", "-c", "./download_models.sh && python3 deepstream_app.py"]
