FROM python:3.13-slim
LABEL org.opencontainers.image.title="SwiftRecs"
LABEL org.opencontainers.image.description="Personal recommendations and remote play for a Remux media server"
LABEL org.opencontainers.image.source="https://github.com/daivikpatel9/SwiftRecs"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data PORT=3233
WORKDIR /srv
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
COPY app ./app
# Film model trained offline on MovieLens ratings (see tools/train_ease.py and the README credits).
COPY model/ease-hybrid.sqlite model/series-sim.sqlite model/feel.sqlite ./model/
VOLUME /data
EXPOSE 3233
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','3233')+'/api/health',timeout=4)"
CMD ["python", "-m", "app"]
