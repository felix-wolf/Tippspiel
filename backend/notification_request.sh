#!/bin/bash

set -e

source /etc/tippspiel/backend.env

curl --silent \
     --show-error \
     --fail \
     --header "X-Task-Token: ${TIPPSPIEL_TASK_API_TOKEN}" \
     https://tippspiel.me/api/notification/check

curl --silent \
     --show-error \
     --fail \
     --header "X-Task-Token: ${TIPPSPIEL_TASK_API_TOKEN}" \
     https://tippspiel.me/api/results/check