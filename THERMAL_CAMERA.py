import os
import re
import sys
import time
import board
import busio
import numpy as np
import adafruit_mlx90640
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import subprocess
from tkinter import Tk, Toplevel, Label, Button as TkButton, filedialog
from tkinter import Frame, Canvas
from PIL import ImageTk

# CONFIG
REFRESH_RATE = adafruit_mlx90640.RefreshRate.REFRESH_16_HZ
DISPLAY_WIDTH = 640
DISPLAY_HEIGHT = 480
MIN_TEMP = 20
MAX_TEMP = 80

root = None

# Global state
# If someone is maintaining this, this code is all ai and i dont know how to remove this global vars
recording = False
video_process = None
mlx = None
i2c = None
should_restart = False
df = None
last_vid_dir = None

def initialize_sensor():
    """Initialize or reinitialize the sensor lowk i dont even know what this does"""
    global i2c, mlx, root
    error_shown = False
    while True:
        try:
            # Close existing connections if any
            if i2c is not None:
                try:
                    i2c.deinit()
                except:
                    pass
            
            time.sleep(0.2)  # Give hardware time to reset
            
            # Create new I2C connection
            i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
            
            # Brief delay for I2C to stabilize
            time.sleep(0.1)
            
            # Lock the bus
            while not i2c.try_lock():
                pass
            
            i2c.unlock()
            
            # Initialize sensor
            mlx = adafruit_mlx90640.MLX90640(i2c)
            mlx.refresh_rate = REFRESH_RATE
            
            # Flush initial readings
            dummy = np.zeros((24*32,))
            for _ in range(5):
                try:
                    mlx.getFrame(dummy)
                    time.sleep(0.05)
                except:
                    pass
            
            print("\rSensor initialized          ", end='', flush=True)
            return True
        except Exception as e:
            print(f"\rSensor init failed: {e}  ", end='', flush=True)
            return True
            # if not error_shown:
            #     error_shown=True
                #show_error_popup(root, "NO CAMERA ATTACHED DURING INIT. PLEASE SEE SUPERVISOR.")

def full_restart():
    """Complete restart of the application"""
    global should_restart, root
    print("\n\nRestarting application...")
    
    # Stop recording if active
    stop_recording()
    
    # Close I2C
    if i2c is not None:
        try:
            i2c.deinit()
        except:
            pass
    
    # Close window
    if root:
        root.quit()
        root.destroy()
    
    # Restart Python script
    python = sys.executable
    os.execl(python, python, *sys.argv)

def create_colormap():
    """Create inferno-like colormap (256 colors)"""
    colors = []
    for i in range(256):
        if i < 64:
            r, g, b = i*2, 0, i*3
        elif i < 128:
            r, g, b = 128 + (i-64)*2, 0, 192 - (i-64)*2
        elif i < 192:
            r, g, b = 255, (i-128)*4, 0
        else:
            r, g, b = 255, 255, (i-192)*4
        colors.extend([r, g, b])
    return colors

def temp_to_image(data_array, vmin, vmax, colormap):
    """Convert temperature array to RGB image with exponential scaling"""
    normalized = np.clip((data_array - vmin) / (vmax - vmin), 0, 1)
    normalized = np.power(normalized, 1.5)
    normalized = (normalized * 255).astype(np.uint8)
    normalized = np.fliplr(normalized)
    img = Image.fromarray(normalized, mode='P')
    img.putpalette(colormap)
    img = img.convert('RGB')
    img = img.resize((DISPLAY_WIDTH, DISPLAY_HEIGHT), Image.NEAREST)
    return img

def create_colorbar(colormap, vmin, vmax, width=60, height=DISPLAY_HEIGHT):
    """Create a vertical colorbar with temperature labels"""
    gradient = np.linspace(255, 0, height).astype(np.uint8)
    gradient = np.tile(gradient.reshape(-1, 1), (1, width))
    
    colorbar = Image.fromarray(gradient, mode='P')
    colorbar.putpalette(colormap)
    colorbar = colorbar.convert('RGB')
    
    draw = ImageDraw.Draw(colorbar)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
    except:
        font = ImageFont.load_default()
    
    num_labels = 5
    for i in range(num_labels):
        temp = vmax - (vmax - vmin) * i / (num_labels - 1)
        y_pos = int(height * i / (num_labels - 1))
        label = f"{temp:.0f}°C"
        bbox = draw.textbbox((0, 0), label, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        draw.rectangle([5, y_pos - text_height//2 - 2, 
                       5 + text_width + 4, y_pos + text_height//2 + 2], 
                      fill=(0, 0, 0))
        draw.text((7, y_pos - text_height//2), label, fill=(255, 255, 255), font=font)
    
    return colorbar

def validate_filename(filepath):
    """Check if filename contains invalid characters"""
    if not filepath:
        return False, "No filename provided"
    
    filename = os.path.splitext(os.path.basename(filepath))[0]
    invalid_chars = re.findall(r'[^a-zA-Z0-9_\-\s]', filename)
    
    if invalid_chars:
        unique_chars = ''.join(set(invalid_chars))
        return False, f"Invalid characters found: {unique_chars}\n\nOnly letters, numbers, spaces, hyphens, and underscores are allowed."
    
    if len(filename) == 0:
        return False, "Filename cannot be empty"
    
    return True, "Valid"

def show_error_popup(parent, message, title="Error"):
    """Display error message in a non-blocking popup window"""
    popup = Toplevel(parent)
    popup.title(title)
    popup.geometry("400x150")
    
    # Center on parent
    parent.update_idletasks()
    parent_x = parent.winfo_x()
    parent_y = parent.winfo_y()
    parent_width = parent.winfo_width()
    parent_height = parent.winfo_height()
    
    popup_x = parent_x + (parent_width - 400) // 2
    popup_y = parent_y + (parent_height - 150) // 2
    popup.geometry(f"400x150+{popup_x}+{popup_y}")
    
    # Message
    msg_label = Label(popup, text=message, wraplength=350, pady=20)
    msg_label.pack()
    
    # OK button
    ok_btn = TkButton(popup, text="OK", command=popup.destroy, width=10)
    ok_btn.pack(pady=10)
    
    # Make it stay on top but non-blocking (don't use grab_set())
    popup.transient(parent)

def start_recording(window):
    global recording, video_process, df, last_vid_dir
    df=pd.DataFrame()
    save_path = filedialog.asksaveasfilename(
        defaultextension=".mp4",
        filetypes=[("MP4 Video", "*.mp4"), ("All Files", "*.*")],
        title="Save video as..."
    )
    
    if not save_path:
        return
    
    is_valid, error_message = validate_filename(save_path)
    if not is_valid:
        show_error_popup(window, error_message)
        return
    else:
        last_vid_dir = save_path
    
    colorbar_width = 60
    video_width = DISPLAY_WIDTH + colorbar_width
    
    video_process = subprocess.Popen(
        [
            'ffmpeg',
            '-y',
            '-f', 'rawvideo',
            '-vcodec', 'rawvideo',
            '-pix_fmt', 'rgb24',
            '-s', f'{video_width}x{DISPLAY_HEIGHT}',
            '-r', '7',
            '-i', '-',
            '-an',
            '-vcodec', 'libx264',
            '-pix_fmt', 'yuv420p',
            save_path
        ],
        stdin=subprocess.PIPE
    )
    recording = True
    print(f"Recording started: {save_path}")

def stop_recording():
    global recording, video_process
    
    recording = False
    if video_process:
        try:
            video_process.stdin.close()
            video_process.wait()
        except:
            pass
        video_process = None
        print("Recording stopped")
    if last_vid_dir != None:
        df.to_csv(last_vid_dir[:-3] + "csv", index=False)

def save_screenshot(img, window):
    save_path = filedialog.asksaveasfilename(
        defaultextension=".png",
        filetypes=[("PNG Image", "*.png"), ("All Files", "*.*")],
        title="Save screenshot as..."
    )
    if save_path:
        is_valid, error_message = validate_filename(save_path)
        if not is_valid:
            show_error_popup(window, error_message)
            return
        img[0].save(save_path)

        current_time = time.asctime()
        flat_data = img[1].flatten()  # Flatten the 2D array
        new_row = pd.DataFrame([{
            "Time": current_time, 
            "Average Temperature (°C)": np.mean(flat_data), 
            "Max Temperature (°C)": np.max(flat_data), 
            "Min Temperature (°C)": np.min(flat_data)#, 
            #"Raw Data": str(flat_data.tolist())
        }])
        new_row.to_csv(save_path[:-3] + "csv", index=False)

        print(f"Screenshot saved: {save_path}")

def make_csv(raw_data):
    global df
    current_time = time.asctime()
    flat_data = raw_data.flatten()  # Flatten the 2D array
    new_row = pd.DataFrame([{
        "Time": current_time, 
        "Average Temperature (°C)": np.mean(flat_data), 
        "Max Temperature (°C)": np.max(flat_data), 
        "Min Temperature (°C)": np.min(flat_data),
        #, 
        #"Raw Data": str(flat_data.tolist())
    }])
    df = pd.concat([df, new_row], ignore_index=True)



class DraggableLabel:
    def __init__(self, canvas):
        self.canvas = canvas
        self.x = DISPLAY_WIDTH-80
        self.y = 20
        self.drag_start_x = 0
        self.drag_start_y = 0
        
        # Create background rectangle
        self.bg_rect = canvas.create_rectangle(
            self.x - 60, self.y - 20,
            self.x + 60, self.y + 20,
            fill='black', outline='yellow', width=2
        )
        
        # Create text
        self.text = canvas.create_text(
            self.x, self.y,
            text="Center: --°C",
            fill='yellow',
            font=('DejaVu Sans', 10, 'bold')
        )
        
        # Bind mouse events
        canvas.tag_bind(self.bg_rect, '<Button-1>', self.on_press)
        canvas.tag_bind(self.bg_rect, '<B1-Motion>', self.on_drag)
        canvas.tag_bind(self.text, '<Button-1>', self.on_press)
        canvas.tag_bind(self.text, '<B1-Motion>', self.on_drag)
    
    def on_press(self, event):
        self.drag_start_x = event.x - self.x
        self.drag_start_y = event.y - self.y
    
    def on_drag(self, event):
        self.x = event.x - self.drag_start_x
        self.y = event.y - self.drag_start_y
        self.update_position()
    
    def update_position(self):
        self.canvas.coords(self.text, self.x, self.y)
        self.canvas.coords(
            self.bg_rect,
            self.x - 60, self.y - 20,
            self.x + 60, self.y + 20
        )
    
    def update_temp(self, temp):
        self.canvas.itemconfig(self.text, text=f"Center: {temp:.1f}°C")

def main():
    global root, mlx
    
    root = Tk()
    
    print("Initializing sensor...")
    if not initialize_sensor():
        print("Failed to initialize sensor. Exiting.")
        return
    
    colormap = create_colormap()
    
    root.title("MLX90640 Thermal Camera")
    
    # Create canvas for image and draggable temp display
    canvas = Canvas(root, width=DISPLAY_WIDTH + 60, height=DISPLAY_HEIGHT)
    canvas.pack()
    
    # Create draggable temperature label
    temp_label = DraggableLabel(canvas)
    
    button_frame = Frame(root)
    button_frame.pack(pady=10)
    
    btn_record = TkButton(button_frame, text="Start Recording", 
                          command=lambda: start_recording(root), width=15)
    btn_record.pack(side='left', padx=5)
    
    btn_stop = TkButton(button_frame, text="Stop Recording", 
                        command=stop_recording, width=15)
    btn_stop.pack(side='left', padx=5)
    
    current_img = [None, None]
    btn_screenshot = TkButton(button_frame, text="Screenshot", 
                             command=lambda: save_screenshot(current_img, root) if current_img[0] else None,
                             width=15)
    btn_screenshot.pack(side='left', padx=5)
    
    # Add restart button
    btn_restart = TkButton(button_frame, text="RESTART", 
                          command=full_restart, width=15, bg='orange')
    btn_restart.pack(side='left', padx=5)
    
    frame = np.zeros((24*32,))
    fps_times = []
    vmin, vmax = MIN_TEMP, MAX_TEMP
    consecutive_errors = [0]
    error_start_time = [None]
    
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except:
        font = ImageFont.load_default()
    
    colorbar_img = create_colorbar(colormap, vmin, vmax)
    
    def update_frame():
        global recording, video_process, mlx
        
        t_start = time.monotonic()
        
        try:
            # Get fresh sensor data
            mlx.getFrame(frame)
            data_array = np.reshape(frame, (24, 32))
            
            # Calculate center 3x3 average temperature
            center_row = 12  # 24 rows, center is row 12
            center_col = 16  # 32 cols, center is col 16
            center_3x3 = data_array[center_row-1:center_row+2, center_col-1:center_col+2]
            avg_temp = np.mean(center_3x3)
            
            # Update draggable label
            temp_label.update_temp(avg_temp)
            
            # Reset error counter on success
            consecutive_errors[0] = 0
            error_start_time[0] = None
            
            # Convert to image
            img = temp_to_image(data_array, vmin, vmax, colormap)
            current_img[1] = data_array
            
            # Combine thermal image with colorbar
            combined_width = DISPLAY_WIDTH + colorbar_img.width
            combined = Image.new('RGB', (combined_width, DISPLAY_HEIGHT))
            combined.paste(img, (0, 0))
            combined.paste(colorbar_img, (DISPLAY_WIDTH, 0))
            
            # Add FPS overlay
            draw = ImageDraw.Draw(combined)
            if len(fps_times) > 0:
                fps = len(fps_times) / sum(fps_times)
                draw.text((10, 10), f"FPS: {fps:.1f}", fill=(0, 255, 0), font=font)
            
            # Add recording indicator
            if recording:
                draw.ellipse((DISPLAY_WIDTH-40, 10, DISPLAY_WIDTH-10, 40), fill=(255, 0, 0))
                make_csv(data_array)

            draw.rectangle(xy=(DISPLAY_WIDTH/2 - 15, DISPLAY_HEIGHT/2 - 15, DISPLAY_WIDTH/2 + 15, DISPLAY_HEIGHT/2 + 15), outline='red',width=2)
            
            # Update display
            photo = ImageTk.PhotoImage(combined)
            canvas.delete("image")
            canvas.create_image(0, 0, anchor='nw', image=photo, tags="image")
            canvas.tag_lower("image")
            canvas.image = photo
            current_img[0] = combined
            
            # Write to video if recording
            if recording and video_process:
                try:
                    video_process.stdin.write(combined.tobytes())
                except:
                    stop_recording()
            
            # Calculate FPS
            frame_time = time.monotonic() - t_start
            fps_times.append(frame_time)
            if len(fps_times) > 30:
                fps_times.pop(0)
            
            if len(fps_times)/sum(fps_times) < 3:
                full_restart()

            print(f"\rFPS: {len(fps_times)/sum(fps_times):.1f}  ", end='', flush=True)
            
            root.after(1, update_frame)
            
        except (OSError, ValueError, RuntimeError, AttributeError) as e:
            if consecutive_errors[0] == 0:
                show_error_popup(root, "NO CAMERA ATTACHED. PLEASE SEE SUPERVISOR.")
            consecutive_errors[0] += 1
            
            # Track how long we've been in error state
            if error_start_time[0] is None:
                error_start_time[0] = time.time()
            
            # After 5 consecutive errors, reinitialize sensor
            if consecutive_errors[0] % 5 == 0:
                print(f"\rReinitializing sensor...      ", end='', flush=True)
                fps_times.clear()
                frame.fill(0)
                
                # Try to reinitialize
                if initialize_sensor():
                    error_start_time[0] = None
                    root.after(100, update_frame)
                else:
                    # Failed to reinit, try again
                    root.after(1000, update_frame)
            else:
                # Just retry quickly for transient errors
                print(f"\rSensor error ({consecutive_errors[0]})...   ", end='', flush=True)
                root.after(100, update_frame)
    
    # Start update loop
    root.after(100, update_frame)
    root.mainloop()
    
    # Cleanup
    if video_process:
        try:
            video_process.stdin.close()
            video_process.wait()
        except:
            pass
    
    if i2c:
        try:
            i2c.deinit()
        except:
            pass

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\nExiting...")
        stop_recording()
    except Exception as e:
        print(f"\nError: {e}")
        stop_recording()