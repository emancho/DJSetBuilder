# process_music.py

import warnings

import numpy as np
import os
import pandas as pd
import mutagen
import librosa
from tqdm import tqdm

# librosa falls back to audioread for formats libsndfile can't decode (MP3/M4A).
# The fallback works fine; silence its benign, noisy warnings.
warnings.filterwarnings("ignore", message="PySoundFile failed")
warnings.filterwarnings("ignore", category=FutureWarning)

# --- Configuration (CLI defaults only; the GUI passes its own paths) ---
MUSIC_DIRECTORY = '/Users/edboi/Desktop/MEET ME AT MY HOUSE'
OUTPUT_CSV = 'music_library.csv'
SUPPORTED_EXTENSIONS = ['.mp3', '.wav', '.flac', '.m4a']

# --- Main Logic ---
def analyze_music_library(music_directory, output_csv, progress_callback=None):
    """
    Scan a directory for audio files, extract metadata and BPM,
    and save the results to a CSV file.

    Args:
        music_directory: Folder to scan recursively for audio files.
        output_csv: Path to write the resulting CSV to.
        progress_callback: Optional callable(current, total, filename) invoked
            after each file is processed — used by the GUI to drive a progress bar.

    Returns:
        (songs_written, output_csv) tuple.
    """
    print(f"Starting analysis of music in: {music_directory}")

    # 1. Find all supported audio files recursively
    audio_files = []
    for root, _, files in os.walk(music_directory):
        for file in files:
            if any(file.lower().endswith(ext) for ext in SUPPORTED_EXTENSIONS):
                audio_files.append(os.path.join(root, file))

    if not audio_files:
        print("No audio files found in the specified directory.")
        return 0, output_csv

    total = len(audio_files)
    print(f"Found {total} audio files. Extracting data...")

    # 2. Loop through each file and extract information
    all_song_data = []
    for i, file_path in enumerate(tqdm(audio_files, desc="Analyzing Songs"), 1):
        try:
            # Extract Metadata with Mutagen
            default_title = os.path.splitext(os.path.basename(file_path))[0]
            audio = mutagen.File(file_path, easy=True)
            if audio is None:
                # File has no readable tags; still analyze its BPM below.
                artist, title = 'Unknown Artist', default_title
            else:
                artist = (audio.get('artist') or ['Unknown Artist'])[0]
                title = (audio.get('title') or [default_title])[0]

            # Analyze BPM with Librosa (first 60s is enough for tempo, and much faster)
            y, sr = librosa.load(file_path, duration=60)
            tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
            bpm = int(round(float(np.atleast_1d(tempo)[0])))

            all_song_data.append({
                'artist': artist,
                'title': title,
                'bpm': bpm
            })
        except Exception as e:
            tqdm.write(f"Could not process {os.path.basename(file_path)}: {e}")
        finally:
            # Report progress after every file (success or failure) so the bar advances.
            if progress_callback:
                progress_callback(i, total, os.path.basename(file_path))

    # 3. Save the collected data to a CSV file
    if not all_song_data:
        print("Could not extract data from any files.")
        return 0, output_csv

    df = pd.DataFrame(all_song_data)
    df.to_csv(output_csv, index=False, encoding='utf-8')

    print(f"Analysis complete. Data for {len(all_song_data)} songs saved to '{output_csv}'.")
    return len(all_song_data), output_csv

# --- Execution ---
if __name__ == "__main__":
    analyze_music_library(MUSIC_DIRECTORY, OUTPUT_CSV)
