FROM docker:29-dind
COPY registry/ca.crt /etc/docker/certs.d/registry:5000/ca.crt
