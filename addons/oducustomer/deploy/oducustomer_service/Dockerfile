FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir aiohttp==3.13.3 aiosmtplib==5.0.0 Babel==2.10.3
COPY worker.py spool.py gateway.py identify_contract.py signup.py public_i18n.py one_click.py personalization.py ./
RUN mkdir -p /var/lib/oducustomer && chown 65534:65534 /var/lib/oducustomer
USER 65534:65534
CMD ["python", "-u", "worker.py"]
