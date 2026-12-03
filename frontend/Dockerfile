FROM node:22-alpine AS builder

WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ARG VITE_API_URL=
ARG VITE_MEDIAMTX_WEBRTC_URL=http://localhost:8889
ARG VITE_MEDIAMTX_HLS_URL=http://localhost:8888
ARG VITE_STREAM_PATH=annotated
ENV VITE_API_URL=$VITE_API_URL \
    VITE_MEDIAMTX_WEBRTC_URL=$VITE_MEDIAMTX_WEBRTC_URL \
    VITE_MEDIAMTX_HLS_URL=$VITE_MEDIAMTX_HLS_URL \
    VITE_STREAM_PATH=$VITE_STREAM_PATH

RUN npm run build

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /build/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:80/ || exit 1
