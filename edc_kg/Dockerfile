FROM ubuntu:latest

# Prevent interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive

# Update and install system packages
RUN apt update && apt install -y \
    curl \
    wget \
    git \
    vim \
    build-essential

# Install Python
RUN apt install -y python3 python3-pip python3-venv
RUN ln -s /usr/bin/python3 /usr/bin/python

# Install uv (fast Python package manager)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh

# Set working directory
WORKDIR /workspace

# Default command
CMD ["bash"]
