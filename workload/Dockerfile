FROM scratch
COPY --chmod=0555 workload /workload
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/workload"]
