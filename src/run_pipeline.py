#!/usr/bin/env python3
"""
Main pipeline runner for the Whop Content Rewards clipping pipeline.
CLI interface for running the complete scraping, analysis, clipping, and notification workflow.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Dict, Any

# Ensure src is in path for imports when run from project root
_project_root = Path(__file__).parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from config import (
    load_campaigns,
    get_campaign_by_id,
    get_active_campaigns,
    get_api_keys,
    RAW_CLIPS_DIR,
    READY_TO_POST_DIR
)
from scout_agent import (
    extract_video_id,
    scout_video,
    fetch_transcript_with_timestamps
)
from hook_agent import generate_hook_agent_output
from clipper_agent import run_clipper_pipeline
from notifier_agent import send_clipped_video


def parse_arguments() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description='Whop Content Rewards Clipping Pipeline',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  # Dry run - analyze transcript only
  python src/run_pipeline.py --url "https://youtube.com/watch?v=..." --dry-run
  
  # Full pipeline with default campaign
  python src/run_pipeline.py --url "https://youtube.com/watch?v=..."
  
  # Specific campaign with multiple clips
  python src/run_pipeline.py --url "https://youtube.com/watch?v=..." --campaign-id sample_campaign --max-clips 3

  # GitHub Actions compatible
  python src/run_pipeline.py --url "${{ secrets.VIDEO_URL }}" --campaign-id "${{ secrets.CAMPAIGN_ID }}"
        '''
    )
    
    parser.add_argument(
        '--url',
        type=str,
        required=True,
        help='YouTube video URL to process'
    )
    
    parser.add_argument(
        '--campaign-id',
        type=str,
        default=None,
        help='Campaign ID to use (default: first active campaign)'
    )
    
    parser.add_argument(
        '--max-clips',
        type=int,
        default=1,
        help='Maximum number of clips to generate (default: 1)'
    )
    
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Fetch transcript and run analysis without downloading/rendering/sending'
    )
    
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose output'
    )
    
    return parser.parse_args()


def validate_inputs(url: str, campaign_id: Optional[str], dry_run: bool) -> tuple:
    """Validate all inputs before processing.
    
    Returns:
        Tuple of (video_id, campaign, error_message)
    """
    # Validate URL
    video_id = extract_video_id(url)
    if not video_id:
        return None, None, f"Could not extract video ID from URL: {url}"
    
    # Get campaign
    if campaign_id:
        campaign = get_campaign_by_id(campaign_id)
        if not campaign:
            return None, None, f"Campaign not found: {campaign_id}"
        if not campaign.get('active'):
            return None, None, f"Campaign is not active: {campaign_id}"
    else:
        campaigns = get_active_campaigns()
        if not campaigns:
            return None, None, "No active campaigns found"
        campaign = campaigns[0]
    
    return video_id, campaign, None


def run_pipeline(url: str, campaign_id: Optional[str], max_clips: int, dry_run: bool, verbose: bool) -> int:
    """Run the complete clipping pipeline.
    
    Args:
        url: YouTube video URL
        campaign_id: Optional campaign ID
        max_clips: Maximum clips to generate
        dry_run: If True, skip download/render/send
        verbose: Enable verbose output
        
    Returns:
        Exit code (0 = success, non-zero = error)
    """
    print("=" * 60)
    print("Whop Content Rewards Clipping Pipeline")
    print("=" * 60)
    
    # Validate inputs
    video_id, campaign, error = validate_inputs(url, campaign_id, dry_run)
    if error:
        print(f"Error: {error}")
        return 1
    
    print(f"\nVideo ID: {video_id}")
    print(f"Campaign: {campaign.get('name', campaign.get('id'))}")
    print(f"Max clips: {max_clips}")
    print(f"Dry run: {dry_run}")
    
    # Step 1: Scout video
    print("\n[1/4] Scouting video...")
    if verbose:
        print(f"URL: {url}")
    
    scout_result = scout_video(url)
    if scout_result.get('error'):
        print(f"Scouting error: {scout_result['error']}")
        return 1
    
    transcript = scout_result.get('transcript')
    transcript_with_timestamps = scout_result.get('transcript_with_timestamps')
    
    if not transcript:
        print("No transcript available for this video")
        return 1
    
    print(f"Transcript length: {len(transcript)} characters")
    
    # Step 2: Generate clip proposals
    print("\n[2/4] Generating clip proposals...")
    hook_result = generate_hook_agent_output(
        transcript,
        transcript_with_timestamps,
        campaign,
        max_clips
    )
    
    if not hook_result.get('clips'):
        print("No valid clips generated")
        return 1
    
    print(f"Generated {len(hook_result['clips'])} clip proposal(s)")
    
    # Dry run: output JSON and exit
    if dry_run:
        print("\n[DRY RUN] Would process the following clips:")
        print(json.dumps(hook_result, indent=2))
        return 0
    
    # Step 3: Process clips
    print("\n[3/4] Processing clips...")
    processed_results = []
    
    for clip in hook_result['clips']:
        print(f"\nProcessing: {clip.get('title', 'Untitled')}")
        print(f"  Start: {clip.get('start_sec')}s, End: {clip.get('end_sec')}s")
        print(f"  Climax hook: {clip.get('climax_hook_sec')}s")
        
        result = run_clipper_pipeline(video_id, clip, 1)
        processed_results.extend(result.get('clips', []))
    
    print(f"\nProcessed {len(processed_results)} clip(s)")
    
    # Step 4: Notify
    print("\n[4/4] Sending to Telegram...")
    api_keys = get_api_keys()
    
    if not api_keys.get('telegram_bot_token') or not api_keys.get('telegram_chat_id'):
        print("Telegram credentials not configured - skipping notification")
    else:
        sent = 0
        for clip in processed_results:
            if send_clipped_video(Path(clip['output_path']), clip, campaign, video_id):
                sent += 1
        print(f"Sent {sent}/{len(processed_results)} clips to Telegram")
    
    # Summary
    print("\n" + "=" * 60)
    print("Pipeline Complete")
    print("=" * 60)
    
    output_files = [Path(c['output_path']) for c in processed_results]
    if output_files:
        print("\nOutput files:")
        for f in output_files:
            print(f"  {f}")
    
    return 0


def main() -> int:
    """Main entry point."""
    args = parse_arguments()
    
    try:
        return run_pipeline(
            url=args.url,
            campaign_id=args.campaign_id,
            max_clips=args.max_clips,
            dry_run=args.dry_run,
            verbose=args.verbose
        )
    except KeyboardInterrupt:
        print("\nInterrupted by user")
        return 130
    except Exception as e:
        print(f"Pipeline error: {e}")
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())