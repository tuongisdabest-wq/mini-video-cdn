set -ex
mkdir -p smoke/www/hls
ffmpeg -loglevel error -f lavfi -i testsrc=size=640x360:rate=25 -f lavfi -i sine -t 20 -c:v libx264 -pix_fmt yuv420p -g 50 -c:a aac -f hls -hls_time 2 -hls_playlist_type vod smoke/www/hls/v.m3u8
printf '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360\nv.m3u8\n' > smoke/www/hls/master.m3u8
i=1
for c in "0x17607a" "0x8a3f62" "0x2f6f4a" "0xb06a28" "0x123e4f" "0x46307a"; do
  ffmpeg -loglevel error -y -f lavfi -i "gradients=size=640x360:c0=$c:c1=0x0c0d12:x0=0:y0=0:x1=640:y1=360" -frames:v 1 smoke/www/hls/t$i.jpg
  i=$((i+1))
done
python3 smoke/mock.py > /tmp/mock.log 2>&1 &
mock=$!
sleep 2
python3 smoke/drive.py
for u in tmdb/movie/550?language=vi-VN tmdbimg/w185/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg tmdbimg/w342/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg tmdbimg/w780/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code} %{content_type}' "https://tmdb-proxy.tuongisdabest.workers.dev/$u")"
done > smoke/shots/proxy.txt
kill $mock
