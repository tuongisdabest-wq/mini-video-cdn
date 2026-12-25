set -ex
mkdir -p smoke/www/hls
ffmpeg -loglevel error -f lavfi -i testsrc=size=640x360:rate=25 -f lavfi -i sine -t 20 -c:v libx264 -pix_fmt yuv420p -g 50 -c:a aac -f hls -hls_time 2 -hls_playlist_type vod smoke/www/hls/v.m3u8
printf '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360\nv.m3u8\n' > smoke/www/hls/master.m3u8
python3 smoke/mock.py > /tmp/mock.log 2>&1 &
mock=$!
sleep 2
python3 smoke/drive.py
kill $mock
